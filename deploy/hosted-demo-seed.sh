#!/usr/bin/env bash
set -euo pipefail
set +x

image=${1:?Pass the local application image or digest}
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
data=/srv/diario-hosted-demo/privacy

for file in analysis.token demo-patients.json; do
  if [[ ! -s "$data/$file" ]]; then
    echo "Initialize the hosted privacy service first." >&2
    exit 1
  fi
done

common=(--rm --network host --workdir /app --entrypoint python
  --env OMP_NUM_THREADS=1 --env OPENBLAS_NUM_THREADS=1
  --mount "type=bind,src=$data,dst=/app/data/privacy"
  --mount "type=bind,src=$repo/knowledge_base,dst=/app/knowledge_base,readonly")

docker run "${common[@]}" "$image" -m agents.copilot seed --privacy --synthetic --classify
docker run -i "${common[@]}" "$image" - <<'PY'
import hashlib
import json
import shutil
from pathlib import Path

from agents.copilot.literature import (
    LITERATURE_MANIFEST,
    LiteratureStore,
    build_document,
    read_document,
)

if not shutil.which("pdftotext"):
    raise SystemExit("The image must include Poppler to reproduce approved text checksums.")

manifest = json.loads(LITERATURE_MANIFEST.read_text(encoding="utf-8"))
approved = {"PT-001", "PT-002"}
documents = []
for item in manifest["documents"]:
    if item["document_id"] not in approved:
        continue
    if item.get("ingestion_approved") is not True:
        raise SystemExit("A required article is no longer approved.")
    pdf = Path(item["file_path"])
    text = read_document(pdf)
    if (
        hashlib.sha256(pdf.read_bytes()).hexdigest() != item["sha256"]
        or hashlib.sha256(text.encode()).hexdigest() != item["text_sha256"]
    ):
        raise SystemExit(f"Literature checksums do not match: {item['document_id']}.")
    documents.append(build_document(
        document_id=item["document_id"], title=item["title"], authors=item["authors"],
        original_text=text, year=item["publication_year"], doi=item["doi"],
        url=item["source_url"], license=item["license"], synthetic=False,
    ))

if {document.document_id for document in documents} != approved:
    raise SystemExit("The approved literature collection is incomplete.")
store = LiteratureStore("data/privacy/literature.sqlite3")
for document in documents:
    store.save(document)
print(f"Approved literature sources: {len(documents)}")
PY
