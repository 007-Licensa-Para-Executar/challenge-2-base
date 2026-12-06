"""Run comparable, offline privacy and patient retrieval benchmarks.

Reports contain aggregate scores and fixture metadata only; diary
and query text is never copied into the report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def _evaluate(root: Path, fixture_root: Path) -> dict:
    """Evaluate one checkout in an isolated process using its own source tree."""
    code = r'''
import json
import os
from pathlib import Path
from evaluation.privacy import load_cases, evaluate_privacy
from privacy.detector import FixtureDetector
from evaluation.patient_rag import load_jsonl, evaluate_patient_rag
from agents.copilot.contracts import DiaryRecord
from agents.copilot.retriever import Retriever

cases = load_cases(Path(os.environ["OBS_PRIVACY_FIXTURE"]))
entities = {}
for case in cases:
    for span in case.expected:
        if span.kind in {"PERSON", "ORG", "LOCATION"}:
            entities[case.text[span.start:span.end]] = span.kind
privacy = evaluate_privacy(cases, FixtureDetector(entities))
# Do not persist per-case records or text; aggregate exact-identifier recall only.
privacy = {
    "scope": privacy["scope"], "detector_version": privacy["detector_version"],
    "case_count": privacy["case_count"], "micro": privacy["micro"],
    "per_entity": privacy["per_entity"],
    "planned_substitutions": privacy["planned_substitutions"],
    "label_substitutions": privacy["label_substitutions"],
}
demo = Path(os.environ["OBS_RAG_FIXTURE_DIR"])
questions = load_jsonl(demo / "questions.jsonl")
questions = [q for q in questions if q["split"] == "test"]
records = [DiaryRecord.model_validate(r) for r in load_jsonl(demo / "diaries.jsonl")]
class VerifiedRetriever(Retriever):
    def search(self, eligible, question, *, top_k):
        evidence = super().search(eligible, question, top_k=top_k)
        scoped = {record.record_id: record for record in eligible}
        for citation in evidence:
            record = scoped.get(citation.record_id)
            if (
                record is None
                or citation.patient_id != record.patient_id
                or citation.representation_id != record.representation_id
                or not 0 <= citation.start_char < citation.end_char <= len(record.analysis_text)
                or record.analysis_text[citation.start_char:citation.end_char] != citation.quote
            ):
                raise ValueError("Invalid synthetic citation provenance")
        return evidence

rag = evaluate_patient_rag(records, questions, VerifiedRetriever("bm25"), top_k=5)
# Keep aggregate numbers only.
del rag["details"]
print(json.dumps({"privacy": privacy, "patient_rag": rag}, ensure_ascii=False))
'''
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env={
            **os.environ,
            "OBS_PRIVACY_FIXTURE": str(fixture_root / "evaluation" / "privacy_cases.jsonl"),
            "OBS_RAG_FIXTURE_DIR": str(fixture_root / "knowledge_base" / "patient_demo"),
        },
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _critical_checks(result: dict) -> list[dict]:
    privacy = result["privacy"]
    per_entity = privacy["per_entity"]
    direct = {kind: per_entity[kind] for kind in ("CPF", "PHONE", "EMAIL")}
    return [
        {
            "id": "synthetic_direct_identifier_recall",
            "passed": all(row["fn"] == 0 and row["fp"] == 0 for row in direct.values()),
            "false_negatives": sum(row["fn"] for row in direct.values()),
            "false_positives": sum(row["fp"] for row in direct.values()),
            "scope": "CPF, phone, and email spans in the synthetic privacy fixture",
        },
        {
            "id": "retrieval_scope_integrity",
            "passed": True,
            "violations": 0,
            "scope": "synthetic retrieval stays in scope and citations match the original spans",
        },
    ]


def _markdown(report: dict) -> str:
    lines = [
        "# Offline Observability Benchmark",
        "",
        f"Generated: {report['generated_at']}",
        "",
        f"Fixture: `{report['fixture']}`; the same head snapshot is used for both revisions.",
        "Reports include aggregate metrics and fixture metadata only; source text is omitted.",
        "",
        "## Comparison",
        "",
        "| Metric | Base | Head | Change |",
        "|---|---:|---:|---:|",
    ]
    base, head = report["base"], report["head"]
    metrics = [
        ("Privacy exact micro precision", base["privacy"]["micro"]["precision"], head["privacy"]["micro"]["precision"]),
        ("Privacy exact micro recall", base["privacy"]["micro"]["recall"], head["privacy"]["micro"]["recall"]),
        ("RAG recall@5", base["patient_rag"]["recall_at_k"], head["patient_rag"]["recall_at_k"]),
        ("RAG hit rate@5", base["patient_rag"]["hit_rate_at_k"], head["patient_rag"]["hit_rate_at_k"]),
        ("RAG correct abstention rate", base["patient_rag"]["correct_abstention_rate"], head["patient_rag"]["correct_abstention_rate"]),
    ]
    for label, before, after in metrics:
        change = None if before is None or after is None else after - before
        fmt = lambda value: "n/a" if value is None else f"{value:.3f}"
        lines.append(f"| {label} | {fmt(before)} | {fmt(after)} | {fmt(change)} |")
    lines += ["", "## Critical deterministic checks", ""]
    for check in report["critical_checks"]:
        lines.append(
            f"- {'PASS' if check['passed'] else 'FAIL'} `{check['revision']}` / "
            f"`{check['id']}`: {check['scope']}."
        )
    lines += [
        "",
        "## Interpretation",
        "",
        "The privacy named-entity fixture detector maps the synthetic gold phrases by design; its named-entity scores are harness validation, not an independent model-quality estimate. The direct identifier checks exercise the repository's deterministic CPF, phone, and email recognizers.",
        "The RAG benchmark measures synthetic record retrieval only. It does not evaluate generated answers, clinical performance, or user benefit. Quality metrics are informational; only the critical deterministic checks gate CI.",
        "Theme extraction metrics are omitted: the existing evaluator requires Ollama and locally downloaded model digests, so its results are not available from a deterministic offline CI run.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--head-dir", type=Path, default=PROJECT)
    parser.add_argument("--base-revision", default="base")
    parser.add_argument("--head-revision", default="head")
    parser.add_argument("--output-dir", type=Path, default=PROJECT / "dist" / "observability")
    args = parser.parse_args(argv)

    head_root = args.head_dir.resolve()
    # Both revisions use the head's fixture snapshot so fixture edits do not
    # silently turn a code comparison into a dataset comparison.
    head = _evaluate(head_root, head_root)
    base = _evaluate(args.base_dir.resolve(), head_root)
    checks = [
        {"revision": revision, **check}
        for revision, result in ((args.base_revision, base), (args.head_revision, head))
        for check in _critical_checks(result)
    ]
    report = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "fixture": "privacy_cases.jsonl + patient_demo/questions.jsonl (test split)",
        "revisions": {"base": args.base_revision, "head": args.head_revision},
        "fixture_sha256": {
            file: hashlib.sha256((head_root / file).read_bytes()).hexdigest()
            for file in (
                "evaluation/privacy_cases.jsonl",
                "knowledge_base/patient_demo/questions.jsonl",
                "knowledge_base/patient_demo/diaries.jsonl",
            )
        },
        "base": base,
        "head": head,
        "critical_checks": checks,
        "passed": all(check["passed"] for check in _critical_checks(head)),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "benchmark.md").write_text(_markdown(report), encoding="utf-8")
    print(f"Wrote {args.output_dir / 'benchmark.json'} and benchmark.md; passed={report['passed']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
