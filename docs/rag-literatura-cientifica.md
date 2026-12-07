# RAG científico

O componente responde a uma pergunta sobre literatura já ingerida. Na demonstração integrada, o Agente 2 consulta essa biblioteca com a ferramenta `literatura`.

A entrada pública é `search_literature(query, top_k=5, db_path=...)`, em `agents.copilot.literature`. Sem `db_path`, a função lê `LITERATURE_DB_PATH`. Se nenhum dos dois existir, a consulta para em `configuration_error` e não procura um arquivo em `/tmp` nem o catálogo de demonstração do shell.

Nenhum SQLite de literatura entra no repositório. A consulta não cria banco e não usa um caminho padrão.

## Chamada

```python
from agents.copilot.literature import search_literature

result = search_literature(
    "Quais limites éticos a inteligência artificial impõe à psicoterapia?",
    top_k=5,
    db_path="data/literatura.sqlite3",
)
```

A função só aceita a pergunta e o corte. Não há identificador de paciente. O recuperador é o BM25 já aprovado, com a diversificação e a suficiência quantitativa atuais. E5 não entra nesse caminho: um serviço configurado com esse backend devolve `configuration_error`.

O shell integrado oferece a ferramenta de literatura em `/rag → chat`.

## Resposta

`LiteratureConsultation` separa o que foi ordenado do que pode ser citado.

| Campo | Conteúdo |
|---|---|
| `query_original` | Pergunta recebida |
| `status` | `evidence`, `insufficient_evidence`, `empty_corpus`, `configuration_error` ou `error` |
| `evidence_sufficient` | Verdadeiro somente quando `status` é `evidence` |
| `answer_extractive` | Trechos mantidos, sem síntese por modelo |
| `sources` | Citações que passaram na suficiência |
| `retrieved_passages` | Trechos depois da diversificação, antes do filtro de suficiência |
| `retrieval_backend` | `bm25` |
| `limitations` | O escore não é probabilidade; a resposta não é diagnóstico; não há número de página |

Cada `LiteraturePassage` traz `document_id`, `chunk_id`, `title`, `authors`, `year`, `doi`, `source_url`, `license`, `quote_text`, `start_char` e `end_char`. O `chunk_id` tem a forma `registro:início:fim`. O intervalo aponta para o texto autorizado. O pipeline não inventa página.

`evidence` exige ao menos uma fonte. `error` e `configuration_error` trazem `error_code` e não devolvem sucesso com texto vazio. Corpus sem documento utilizável é `empty_corpus`. Arquivo ausente, diretório ou caminho em branco é `configuration_error`. Arquivo ilegível é `error` com `storage_error`.

## Citação e abstenção

A citação visível repete o trecho e a origem: título, autores, ano e DOI ou URL. Documento sem DOI usa a URL. A bibliografia fica armazenada e fora da busca.

A abstenção ocorre quando o documento pedido não está no acervo, quando o BM25 não acha trecho, ou quando o filtro recusa os trechos ordenados. Nesse último caso, `retrieved_passages` pode continuar preenchido e `sources` fica vazio. O filtro exige dois termos da pergunta no mesmo trecho, e um termo só quando a pergunta tem um. Pergunta de quantidade (`quantas`, `quantos`, `quanta`, `quantidade`) ainda exige o número junto da unidade. Pergunta conceitual não exige número.

## Licença

`LiteratureStore.save` recusa texto sem licença reconhecida. Entram os demonstrativos sintéticos com hash fixo, os artigos do manifesto oficial cujo texto confere com o SHA-256, e o texto fictício de teste enquanto `PYTEST_CURRENT_TEST` e `LITERATURE_FIXTURES=1` estão ativos. Documento pendente ou negado não é gravado. A consulta não contorna essa porta.

## Limites conhecidos

O BM25 não recupera um trecho que não compartilha vocabulário com a pergunta. A expansão lexical foi medida e rejeitada: piorou a primeira posição e o MRR. A busca híbrida com `multilingual-e5-small` também foi rejeitada no benchmark de 18 perguntas: a Precision@1 caiu de 0,600 para 0,400 e o MRR de passagem de 0,719 para 0,594. O produto não carrega esse modelo.

O recall do benchmark é a cobertura das passagens anotadas, não do corpus. O filtro de dois termos pode descartar um trecho certo que use outras palavras. A checagem de quantidade não olha o trecho vizinho.

## Protótipo no painel

Abra **Literatura científica** em `/psicologa?secao=literatura` e escreva uma pergunta temática. A tela usa `POST /api/psicologa/literatura` com `{"question":"..."}`. O chat continua usando `POST /api/psicologa/rag` com `/literatura`. Os dois caminhos usam a mesma coleção BM25 e os mesmos filtros de licença e suficiência. A resposta traz título, autores, DOI ou URL, licença e trecho literal.

A tela está disponível na demonstração integrada (`DIARY_INTEGRATION_DEMO=1`) via loopback. O servidor rejeita pedidos em produção, de outra origem ou com `REQUIRE_PSICOLOGA_AUTH=true`. O cookie do paciente pertence ao diário. Para a tela dedicada, o módulo chama `POST /v1/redact-topic` na API local de privacidade, usando a credencial analítica. A operação substitui identificadores detectados e dispensa cadastro de paciente, banco de diários e cofre.

A coleção integrada fica em `data/privacy/literature.sqlite3`. Prepare o corpus de demonstração com o [guia da integração](contrato-integracao-agentes.md) ou monte a coleção de artigos autorizados conforme abaixo.

O ambiente local usa o lockfile do projeto, sem o extra de embeddings:

```bash
uv sync --locked --python 3.12
```

A base integrada fica em `data/privacy/literature.sqlite3`, fora do Git. Para reconstruí-la, confira o PDF e o texto de PT-001 e PT-002 com o manifesto e grave só esses dois, pela mesma porta de licença da biblioteca:

```bash
PYTHONPATH=. .venv/bin/python - <<'PY'
import hashlib
import json
from pathlib import Path
from agents.copilot.literature import (
    LITERATURE_MANIFEST, LiteratureStore, build_document, read_document,
)
root = Path(".").resolve()
target = root / "data" / "privacy" / "literature.sqlite3"
manifest = json.loads(LITERATURE_MANIFEST.read_text(encoding="utf-8"))
store = LiteratureStore(target)
body = 0
for item in manifest["documents"]:
    if item["document_id"] not in {"PT-001", "PT-002"}:
        continue
    if item.get("ingestion_approved") is not True:
        raise SystemExit(item["document_id"])
    pdf = root / item["file_path"]
    file_hash = hashlib.sha256(pdf.read_bytes()).hexdigest()
    text = read_document(pdf)
    text_hash = hashlib.sha256(text.encode()).hexdigest()
    if file_hash != item["sha256"] or text_hash != item["text_sha256"]:
        raise SystemExit(f"hash divergente em {item['document_id']}")
    document = build_document(
        document_id=item["document_id"], title=item["title"], authors=item["authors"],
        original_text=text, year=item["publication_year"], doi=item["doi"],
        url=item["source_url"], license=item["license"], synthetic=False,
    )
    store.save(document)
    body += sum(len(section.chunk_ids) for section in document.sections if section.role == "body")
if body != 136:
    raise SystemExit(f"corpo inesperado: {body}")
print(target)
PY
```

PT-003 e PT-004 permanecem fora. Suba a API de privacidade e o Next.js conforme o [guia da integração](contrato-integracao-agentes.md).

## Agente 2

O comando `/literatura` passa a pergunta tratada para a busca temática. O serviço consulta a coleção de literatura e usa as fontes que passaram pela verificação de suficiência. As citações de diários, a janela do caso e o histórico do chat ficam restritos às consultas do caso.
