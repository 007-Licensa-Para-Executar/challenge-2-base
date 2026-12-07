"""Extrai e agrega palavras-chave de diários usando KeyBERT e E5 multilíngue."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

MODEL_NAME = "intfloat/multilingual-e5-small"
DOCUMENT_BATCH_SIZE = 32
KEYWORDS_PER_ENTRY = 8
MAX_WORDS = 80

# Negações ficam fora da lista porque mudam o sentido dos relatos.
_PORTUGUESE_STOP_WORDS = """
    a abaixo acerca acima afinal agora ainda além algo alguém alguma algumas algum alguns ali
    ambos antes ao aos após aquela aquelas aquele aqueles aquilo aqui as até através apenas
    cada coisa coisas com como contudo cuja cujas cujo cujos da daquele daquela daquelas
    daqueles das de dela delas dele deles depois dessa dessas desse desses desta destas
    deste destes disso disto do dos durante e ela elas ele eles em embora entre era eram
    essa essas esse esses esta estamos estão estas este estejam esteja estejamos estes
    estou está estavam estiver estiveram estivessem estivermos existem fazem fazendo faz fez
    foi fomos for foram fosse fossem fui há haja hajam havemos haver havia haviam isso isto já lhe lhes logo mais
    mas mediante mesma mesmas mesmo mesmos meu meus minha minhas muita muitas muito muitos
    na nada nas nesse nesta neste nisso no nos nossa nossas nosso nossos num numa nuns
    o os ou outra outras outro outros para pela pelas pelo pelos perante por porque portanto
    qual quais quando quanto quantos quanta quantas que quem quer seja sejam seu seus sua suas sob sobre
    somente tal tais também te tem temos tendo tenha tenham tenho ter terá terão teria teriam
    teu teus toda todas todo todos trás tu tua tuas tudo um uma umas uns você vocês vos
    me mim comigo contigo eu ele ela eles elas nós si consigo se lhe lhes ser sendo sido
    sou somos são será serão seria seriam
    """
PORTUGUESE_STOP_WORDS = frozenset(_PORTUGUESE_STOP_WORDS.split())
_TOKEN_PATTERN = re.compile(r"(?u)\b\w\w+\b")


def _create_keybert() -> Any:
    from keybert import KeyBERT
    from keybert.backend import BaseEmbedder
    from sentence_transformers import SentenceTransformer

    class E5QueryEmbedder(BaseEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.model = SentenceTransformer(MODEL_NAME)

        def embed(self, documents: list[str], verbose: bool = False) -> Any:
            prefixed = [
                document if document.startswith("query: ") else f"query: {document}"
                for document in documents
            ]
            return self.model.encode(
                prefixed,
                convert_to_numpy=True,
                show_progress_bar=verbose,
            )

    return KeyBERT(model=E5QueryEmbedder())


def extract_word_cloud(entries: list[dict[str, Any]], limit: int = MAX_WORDS) -> dict[str, Any]:
    """Conta em quantos relatos cada termo selecionado pelo KeyBERT aparece."""
    documents = [str(entry.get("text") or "").strip() for entry in entries]
    documents = [document for document in documents if document]
    entry_count = len(documents)
    candidates = [
        document
        for document in documents
        if any(
            token.casefold() not in PORTUGUESE_STOP_WORDS
            for token in _TOKEN_PATTERN.findall(document)
        )
    ]
    if not candidates:
        return {"entryCount": entry_count, "words": []}

    model = _create_keybert()
    counts: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"word": "", "count": 0, "score": 0.0}
    )

    for offset in range(0, len(candidates), DOCUMENT_BATCH_SIZE):
        batch = candidates[offset : offset + DOCUMENT_BATCH_SIZE]
        extracted = model.extract_keywords(
            batch,
            keyphrase_ngram_range=(1, 2),
            stop_words=sorted(PORTUGUESE_STOP_WORDS),
            top_n=KEYWORDS_PER_ENTRY,
            use_mmr=True,
            diversity=0.35,
        )
        if len(batch) == 1 and extracted and isinstance(extracted[0], tuple):
            extracted = [extracted]

        for keywords in extracted:
            seen_in_entry: set[str] = set()
            for phrase, score in keywords:
                display = str(phrase).strip()
                normalized = display.casefold()
                if not normalized or normalized in seen_in_entry:
                    continue
                seen_in_entry.add(normalized)
                item = counts[normalized]
                item["word"] = display
                item["count"] += 1
                item["score"] += float(score)

    words = sorted(
        counts.values(),
        key=lambda item: (-item["count"], -item["score"], item["word"].casefold()),
    )[: max(1, min(int(limit), MAX_WORDS))]
    return {
        "entryCount": entry_count,
        "words": [{"word": item["word"], "count": item["count"]} for item in words],
    }
