"""Base de conhecimento TCC (livros e apostilas) com recuperação híbrida BM25 + embeddings."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import Field

from evaluation.literature_hybrid_protocol import RRF_K, reciprocal_rank_fusion

from .contracts import Contract
from .literature import read_document, split_sections
from .retriever import _tokens

TCC_ROOT = Path(__file__).resolve().parents[2] / "knowledge_base" / "tcc"
DEFAULT_TCC_DB = Path("data/tcc_knowledge.sqlite3")
DEFAULT_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"


class TCCBook(Contract):
    """Livro, capítulo ou apostila de TCC ingerida na base de conhecimento."""

    book_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    title: str = Field(min_length=1, max_length=300)
    author: str = Field(default="Material TCC", min_length=1, max_length=200)
    year: int | None = Field(default=None, ge=1900, le=2100)
    source_path: str | None = None
    full_text: str = Field(min_length=1, max_length=2_000_000)


class TCCEvidence(Contract):
    """Trecho recuperado de livro ou apostila de TCC com proveniência completa."""

    chunk_id: str
    book_id: str
    title: str
    author: str
    year: int | None = None
    section: str
    quote: str = Field(min_length=1)
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=1)
    score: float = Field(ge=0.0)
    retrieval_method: Literal["bm25", "hybrid_rrf"]


_SUBHEADING_RE = re.compile(r"(?m)^(?:#{2,3} +(.+)|(T[ÉE]CNICA\s+\d{1,3}\s*[:\-–]\s*.+))$")
_TCC_QUERY_NOISE = frozenset({
    "estou", "tendo", "dificuldade", "ajude", "ajudar", "entender", "posso", "poderia",
    "abordar", "conduzir", "tratar", "lidar", "esse", "essa", "este", "esta", "isso",
    "situacao", "caso", "paciente", "faz", "semanas", "semana", "meses", "mes", "dias",
    "dia", "tcc", "tecnica", "tecnicas", "sugestao", "sugestoes", "orientacao",
})


def _split_tcc_sections(full_text: str) -> list[tuple[str, str]]:
    """Separa seções úteis (#, ##, ###) excluindo bibliografia e trechos incertos."""
    result: list[tuple[str, str]] = []
    for sec_name, sec_body, role in split_sections(full_text):
        if role != "body" or not sec_body.strip():
            continue
        matches = list(_SUBHEADING_RE.finditer(sec_body))
        if not matches:
            result.append((sec_name, sec_body.strip()))
            continue
        preamble = sec_body[: matches[0].start()].strip()
        if preamble and any(
            not line.strip().lower().startswith(("autor:", "ano:"))
            for line in preamble.splitlines()
            if line.strip()
        ):
            result.append((sec_name, preamble))
        for idx, match in enumerate(matches):
            heading = (match.group(1) or match.group(2) or "").strip()
            body_start = match.end()
            body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(sec_body)
            body = sec_body[body_start:body_end].strip()
            if body:
                result.append((heading, body))
    return result


def _snap_word_start(text: str, pos: int, limit: int) -> int:
    """Avança o início do overlap até a fronteira de palavra para não cortar palavras ao meio."""
    if pos <= 0 or text[pos - 1].isspace():
        return pos
    candidates = [found + 1 for sep in (" ", "\n") if (found := text.find(sep, pos, limit)) != -1]
    return min(candidates) if candidates else pos


def _tcc_query_tokens(query: str) -> set[str]:
    base = _tokens(query)
    filtered = [tok for tok in base if tok not in _TCC_QUERY_NOISE]
    return set(filtered or base)


_TOC_LINE_RE = re.compile(r"\.{4,}\s*\d*\s*$")
_BOILERPLATE_RE = re.compile(
    r"(?:ficha\s+catalogr[aá]fica|todos\s+os\s+direitos\s+reservados|"
    r"reservados\s+todos\s+os\s+direitos|proibida\s+a\s+reprodu[cç][aã]o|"
    r"copyright\s*©|©\s*\d{4})",
    re.IGNORECASE,
)


def _is_low_value_chunk(quote: str) -> bool:
    """Descarta trechos de sumário (.... pág) e avisos editoriais/copyright."""
    lines = [line.strip() for line in quote.splitlines() if line.strip()]
    if not lines:
        return True
    toc_lines = sum(bool(_TOC_LINE_RE.search(line)) for line in lines)
    if toc_lines >= 2 or (len(lines) <= 4 and toc_lines >= 1):
        return True
    return bool(_BOILERPLATE_RE.search(quote) and len(quote) < 600)


def chunk_tcc_text(
    book: TCCBook,
    *,
    chunk_chars: int = 800,
    overlap_chars: int = 150,
) -> list[TCCEvidence]:
    """Divide seções do material de TCC em chunks com sobreposição para preservar contexto."""
    if chunk_chars < 100 or overlap_chars < 0 or overlap_chars >= chunk_chars:
        raise ValueError("Parâmetros de chunking inválidos")

    sections = _split_tcc_sections(book.full_text)
    chunks: list[TCCEvidence] = []
    step_floor = max(1, chunk_chars - overlap_chars)

    for sec_idx, (sec_name, sec_body) in enumerate(sections, start=1):
        start = 0
        text_len = len(sec_body)
        while start < text_len:
            end = min(start + chunk_chars, text_len)
            if end < text_len:
                boundary = max(
                    sec_body.rfind("\n\n", start + chunk_chars // 2, end),
                    sec_body.rfind(". ", start + chunk_chars // 2, end),
                    sec_body.rfind(" ", start + chunk_chars // 2, end),
                )
                if boundary > start:
                    end = boundary + (2 if sec_body[boundary : boundary + 2] == ". " else 1)
            quote = sec_body[start:end].strip()
            if quote and not _is_low_value_chunk(quote):
                chunk_id = f"{book.book_id}_s{sec_idx}:{start}:{end}"
                chunks.append(
                    TCCEvidence(
                        chunk_id=chunk_id,
                        book_id=book.book_id,
                        title=book.title,
                        author=book.author,
                        year=book.year,
                        section=sec_name,
                        quote=quote,
                        start_char=start,
                        end_char=end,
                        score=0.0,
                        retrieval_method="bm25",
                    )
                )
            if end >= text_len:
                break
            raw_next = max(start + step_floor // 2, end - overlap_chars)
            snapped = _snap_word_start(sec_body, raw_next, end)
            start = snapped if snapped > start else end
    return chunks


class TCCStore:
    """Armazenamento SQLite da base TCC com cache persistente de embeddings."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).expanduser()

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tcc_books ("
            "book_id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL, "
            "year INTEGER, source_path TEXT, text_hash TEXT NOT NULL, book_json TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tcc_chunks ("
            "chunk_id TEXT PRIMARY KEY, book_id TEXT NOT NULL, section TEXT NOT NULL, "
            "start_char INTEGER NOT NULL, end_char INTEGER NOT NULL, quote TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tcc_embeddings ("
            "chunk_id TEXT NOT NULL, model_name TEXT NOT NULL, text_hash TEXT NOT NULL, "
            "dim INTEGER NOT NULL, vector_blob BLOB NOT NULL, "
            "PRIMARY KEY (chunk_id, model_name, text_hash))"
        )

    def save_book(
        self,
        book: TCCBook,
        *,
        chunk_chars: int = 800,
        overlap_chars: int = 150,
    ) -> str:
        """Persiste livro/apostila e seus chunks de forma idempotente pelo hash do texto."""
        book = TCCBook.model_validate(book.model_dump())
        text_hash = hashlib.sha256(book.full_text.encode("utf-8")).hexdigest()
        chunks = chunk_tcc_text(book, chunk_chars=chunk_chars, overlap_chars=overlap_chars)
        if not chunks:
            raise ValueError("Material TCC sem conteúdo útil para indexação")

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            self._init_schema(conn)
            row = conn.execute(
                "SELECT text_hash FROM tcc_books WHERE book_id = ?", (book.book_id,)
            ).fetchone()
            if row is not None and row[0] == text_hash:
                return "skipped"
            conn.execute(
                "DELETE FROM tcc_embeddings WHERE chunk_id IN "
                "(SELECT chunk_id FROM tcc_chunks WHERE book_id = ?)",
                (book.book_id,),
            )
            conn.execute("DELETE FROM tcc_chunks WHERE book_id = ?", (book.book_id,))
            conn.execute(
                "INSERT OR REPLACE INTO tcc_books VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    book.book_id,
                    book.title,
                    book.author,
                    book.year,
                    book.source_path,
                    text_hash,
                    book.model_dump_json(),
                ),
            )
            conn.executemany(
                "INSERT INTO tcc_chunks VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (c.chunk_id, c.book_id, c.section, c.start_char, c.end_char, c.quote)
                    for c in chunks
                ],
            )
        return "saved"

    def list_chunks(self) -> list[TCCEvidence]:
        """Carrega todos os chunks indexados com metadados dos livros."""
        if not self.db_path.exists():
            return []
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tcc_chunks'"
            ).fetchone():
                return []
            rows = conn.execute(
                "SELECT c.chunk_id, c.book_id, b.title, b.author, b.year, "
                "c.section, c.quote, c.start_char, c.end_char "
                "FROM tcc_chunks c JOIN tcc_books b ON c.book_id = b.book_id "
                "ORDER BY c.book_id, c.start_char"
            ).fetchall()
        return [
            TCCEvidence(
                chunk_id=r[0],
                book_id=r[1],
                title=r[2],
                author=r[3],
                year=r[4],
                section=r[5],
                quote=r[6],
                start_char=r[7],
                end_char=r[8],
                score=0.0,
                retrieval_method="bm25",
            )
            for r in rows
        ]

    def load_cached_vectors(self, model_name: str) -> dict[str, np.ndarray]:
        """Carrega embeddings em cache do SQLite para evitar recálculo por consulta."""
        if not self.db_path.exists():
            return {}
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tcc_embeddings'"
            ).fetchone():
                return {}
            rows = conn.execute(
                "SELECT chunk_id, dim, vector_blob FROM tcc_embeddings WHERE model_name = ?",
                (model_name,),
            ).fetchall()
        vectors: dict[str, np.ndarray] = {}
        for chunk_id, dim, blob in rows:
            vec = np.frombuffer(blob, dtype=np.float32)
            if vec.size == dim:
                vectors[chunk_id] = vec
        return vectors

    def save_cached_vectors(self, model_name: str, items: list[tuple[str, str, np.ndarray]]) -> None:
        """Persiste vetores normalizados por chunk_id + hash do texto."""
        if not items:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            self._init_schema(conn)
            conn.executemany(
                "INSERT OR REPLACE INTO tcc_embeddings VALUES (?, ?, ?, ?, ?)",
                [
                    (chunk_id, model_name, text_hash, int(vec.shape[0]), vec.astype(np.float32).tobytes())
                    for chunk_id, text_hash, vec in items
                ],
            )


def _parse_book_metadata(path: Path, text: str) -> tuple[str, str, int | None]:
    meta_file = path.with_suffix(".json")
    if meta_file.is_file():
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        return (
            str(data.get("title") or path.stem),
            str(data.get("author") or "Material TCC"),
            int(data["year"]) if data.get("year") else None,
        )
    title = path.stem.replace("_", " ").replace("-", " ").title()
    author = "Material TCC"
    year: int | None = None
    for line in text.splitlines()[:10]:
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
        elif stripped.lower().startswith("autor:"):
            author = stripped.split(":", 1)[1].strip() or author
        elif stripped.lower().startswith("ano:"):
            raw_year = stripped.split(":", 1)[1].strip()
            if raw_year.isdigit():
                year = int(raw_year)
    return title, author, year


def _read_tcc_pdf(path: Path) -> str:
    """Extrai texto de PDF de TCC via pypdf (portátil) com fallback para read_document."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        joined = "\n\n".join(p for p in pages if p)
        joined = re.sub(r"(\w)-\n(\w)", r"\1\2", joined)
        joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
        if joined:
            return joined
    except (ImportError, OSError, ValueError):
        pass
    return read_document(path)


def ingest_tcc_file(
    store: TCCStore,
    path: str | Path,
    *,
    book_id: str | None = None,
    title: str | None = None,
    author: str | None = None,
    year: int | None = None,
) -> str:
    """Lê PDF, TXT ou Markdown de TCC e salva na base indexada."""
    file_path = Path(path)
    suffix = file_path.suffix.casefold()
    if suffix == ".md":
        text = file_path.read_text(encoding="utf-8-sig")
    elif suffix == ".pdf":
        text = _read_tcc_pdf(file_path)
    else:
        text = read_document(file_path)
    parsed_title, parsed_author, parsed_year = _parse_book_metadata(file_path, text)
    ascii_stem = "".join(
        c for c in unicodedata.normalize("NFKD", file_path.stem) if not unicodedata.combining(c)
    )
    safe_id = book_id or re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_stem).strip("_")[:80] or "tcc_doc"
    book = TCCBook(
        book_id=safe_id,
        title=title or parsed_title,
        author=author or parsed_author,
        year=year if year is not None else parsed_year,
        source_path=file_path.name,
        full_text=text,
    )
    return store.save_book(book)


def load_tcc_directory(store: TCCStore, directory: str | Path = TCC_ROOT) -> int:
    """Ingere todas as apostilas e livros (.md, .txt, .pdf) de um diretório."""
    base = Path(directory)
    if not base.is_dir():
        return 0
    saved = 0
    for item in sorted(base.iterdir()):
        if not item.is_file() or item.name.casefold() == "readme.md":
            continue
        if item.suffix.casefold() not in {".md", ".txt", ".pdf"}:
            continue
        if ingest_tcc_file(store, item) == "saved":
            saved += 1
    return saved


class TCCRetriever:
    """Recuperador híbrido (BM25 + embeddings locais via RRF) para base TCC."""

    def __init__(
        self,
        store: TCCStore,
        *,
        use_dense: bool = True,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        encoder: Any | None = None,
        min_dense_score: float | None = None,
    ) -> None:
        self.store = store
        self.use_dense = use_dense
        self.model_name = model_name
        self._encoder = encoder
        if min_dense_score is None:
            resolved_name = str(getattr(encoder, "model_name", model_name)).lower()
            self.min_dense_score = 0.865 if "e5" in resolved_name else 0.35
        else:
            self.min_dense_score = min_dense_score
        self._dense_unavailable = False

    def _get_encoder(self) -> Any | None:
        if not self.use_dense or self._dense_unavailable:
            return None
        if self._encoder is not None:
            return self._encoder
        try:
            from models.sbert_embedder import SBERTEmbedder

            self._encoder = SBERTEmbedder(model_name=self.model_name, text_prefix="")
            return self._encoder
        except (ImportError, OSError, RuntimeError, ValueError):
            self._dense_unavailable = True
            return None

    def _encode_texts(self, encoder: Any, texts: list[str], *, is_query: bool) -> np.ndarray:
        is_e5 = "e5" in str(getattr(encoder, "model_name", self.model_name)).lower()
        prefix = ("query: " if is_query else "passage: ") if is_e5 else ""
        prepared = [f"{prefix}{t}" for t in texts] if prefix else texts
        if hasattr(encoder, "encode"):
            vecs = encoder.encode(
                prepared,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
            arr = np.asarray(vecs, dtype=np.float32)
        else:
            arr = np.asarray(encoder.transform(prepared), dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        return arr / norms

    @staticmethod
    def _bm25_scores(chunks: list[TCCEvidence], query: str) -> list[float]:
        docs = [_tokens(f"{c.title} {c.section} {c.quote}") for c in chunks]
        counts = [Counter(tokens) for tokens in docs]
        q_tokens = _tcc_query_tokens(query)
        n_docs = len(docs)
        avg_len = sum(map(len, docs)) / max(n_docs, 1)
        if not avg_len or not q_tokens:
            return [0.0] * n_docs
        scores: list[float] = []
        for tokens, freqs in zip(docs, counts, strict=True):
            total = 0.0
            for tok in q_tokens:
                df = sum(tok in doc for doc in counts)
                tf = freqs[tok]
                if not tf:
                    continue
                idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
                total += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * len(tokens) / avg_len))
            scores.append(total)
        return scores

    def _dense_scores(self, chunks: list[TCCEvidence], query: str) -> dict[str, float] | None:
        encoder = self._get_encoder()
        if encoder is None:
            return None
        model_id = str(getattr(encoder, "model_name", self.model_name))
        try:
            cached = self.store.load_cached_vectors(model_id)
            missing = [c for c in chunks if c.chunk_id not in cached]
            if missing:
                new_vecs = self._encode_texts(
                    encoder, [f"{c.section}: {c.quote}" for c in missing], is_query=False
                )
                to_store = []
                for chunk, vec in zip(missing, new_vecs, strict=True):
                    cached[chunk.chunk_id] = vec
                    h = hashlib.sha256(chunk.quote.encode("utf-8")).hexdigest()
                    to_store.append((chunk.chunk_id, h, vec))
                self.store.save_cached_vectors(model_id, to_store)
            q_vec = self._encode_texts(encoder, [query], is_query=True)[0]
        except (OSError, RuntimeError, ValueError, TypeError):
            self._dense_unavailable = True
            return None

        scores: dict[str, float] = {}
        for chunk in chunks:
            vec = cached.get(chunk.chunk_id)
            if vec is not None and vec.shape[0] == q_vec.shape[0]:
                scores[chunk.chunk_id] = float(q_vec @ vec)
        return scores

    def warm_index(self) -> int:
        """Pré-computa e persiste embeddings de todos os chunks no SQLite."""
        chunks = self.store.list_chunks()
        encoder = self._get_encoder()
        if not chunks or encoder is None:
            return 0
        model_id = str(getattr(encoder, "model_name", self.model_name))
        cached = self.store.load_cached_vectors(model_id)
        missing = [c for c in chunks if c.chunk_id not in cached]
        if missing:
            new_vecs = self._encode_texts(
                encoder, [f"{c.section}: {c.quote}" for c in missing], is_query=False
            )
            to_store = []
            for chunk, vec in zip(missing, new_vecs, strict=True):
                h = hashlib.sha256(chunk.quote.encode("utf-8")).hexdigest()
                to_store.append((chunk.chunk_id, h, vec))
            self.store.save_cached_vectors(model_id, to_store)
        return len(chunks)

    def search(self, query: str, *, top_k: int = 4) -> list[TCCEvidence]:
        """Recupera os trechos mais relevantes de TCC via RRF (BM25 + denso) ou BM25."""
        if not query.strip() or top_k < 1:
            return []
        chunks = self.store.list_chunks()
        if not chunks:
            return []

        by_id = {c.chunk_id: c for c in chunks}
        bm25_list = self._bm25_scores(chunks, query)
        bm25_by_id = {c.chunk_id: s for c, s in zip(chunks, bm25_list, strict=True)}
        bm25_ranking = [
            c.chunk_id
            for c, s in sorted(
                zip(chunks, bm25_list, strict=True),
                key=lambda item: (-item[1], item[0].chunk_id),
            )
            if s > 0
        ]

        dense_by_id = self._dense_scores(chunks, query)
        if dense_by_id:
            dense_ranking = [
                cid
                for cid, s in sorted(dense_by_id.items(), key=lambda item: (-item[1], item[0]))
                if s >= self.min_dense_score
            ]
            # Se nenhum trecho atingiu o piso semântico, abstém em vez de devolver falso positivo lexical.
            if not dense_ranking:
                return []
            bm25_filtered = [cid for cid in bm25_ranking if dense_by_id.get(cid, 0.0) >= self.min_dense_score]
            rankings = [r for r in (dense_ranking, bm25_filtered) if r]
            fused_ids = reciprocal_rank_fusion(rankings, k=RRF_K)[:top_k]
            # Recalcula score normalizado do RRF para ordenação transparente.
            rrf_scores: dict[str, float] = {}
            for ranking in rankings:
                for rank, cid in enumerate(ranking, start=1):
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (RRF_K + rank)
            return [
                by_id[cid].model_copy(
                    update={"score": round(rrf_scores.get(cid, 0.0), 6), "retrieval_method": "hybrid_rrf"}
                )
                for cid in fused_ids
            ]

        return [
            by_id[cid].model_copy(update={"score": round(bm25_by_id[cid], 6), "retrieval_method": "bm25"})
            for cid in bm25_ranking[:top_k]
        ]
