import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  literatureRequestBody,
  mergeCombinedCopilotResult,
  normalizeDiaryEvidence,
  normalizeLiteratureSources,
} from "../app/psicologa/copilotCombinedEvidence.js";

describe("copilotCombinedEvidence", () => {
  it("normalizes diary and literature with source_kind", () => {
    const diary = normalizeDiaryEvidence([{
      chunk_id: "d1:0:10",
      quote: "cobrança de metas",
      source_title: "Diário do paciente · tema estimado: desempenho",
      recorded_at: 1,
    }]);
    const lit = normalizeLiteratureSources([{
      chunk_id: "demo:0:40",
      document_id: "demo_agentes",
      title: "Demonstração: agentes",
      authors: ["Demonstração local"],
      year: 2026,
      doi: null,
      source_url: null,
      quote_text: "agentes conversacionais",
      start_char: 0,
      end_char: 40,
    }]);
    assert.equal(diary[0].source_kind, "diary");
    assert.equal(lit[0].source_kind, "literature");
    assert.match(lit[0].bibliographic, /Demonstração local/);
  });

  it("merges both sources without inventing the missing side", () => {
    const both = mergeCombinedCopilotResult(
      {
        status: "ok",
        evidence: [{ chunk_id: "d1", quote: "trabalho", source_title: "Diário" }],
      },
      {
        status: "evidence",
        sources: [{
          chunk_id: "l1", title: "Artigo demo", authors: ["A"], year: 2026,
          quote_text: "bem-estar", start_char: 0, end_char: 8,
        }],
      },
    );
    assert.equal(both.status, "ok");
    assert.equal(both.generation_mode, "combined");
    assert.equal(both.diary.sufficient, true);
    assert.equal(both.literature.sufficient, true);
    assert.equal(both.warnings.length, 0);

    const onlyDiary = mergeCombinedCopilotResult(
      { status: "ok", evidence: [{ chunk_id: "d1", quote: "trabalho", source_title: "Diário" }] },
      { status: "insufficient_evidence", sources: [] },
    );
    assert.equal(onlyDiary.status, "ok");
    assert.equal(onlyDiary.literature.sufficient, false);
    assert.ok(onlyDiary.warnings.some((w) => /literatura/i.test(w)));

    const onlyLit = mergeCombinedCopilotResult(
      { status: "insufficient_evidence", evidence: [] },
      {
        status: "evidence",
        sources: [{ chunk_id: "l1", title: "Artigo", authors: [], quote_text: "x", start_char: 0, end_char: 1 }],
      },
    );
    assert.equal(onlyLit.status, "ok");
    assert.equal(onlyLit.diary.sufficient, false);

    const none = mergeCombinedCopilotResult(
      { status: "insufficient_evidence", evidence: [] },
      { status: "insufficient_evidence", sources: [] },
    );
    assert.equal(none.status, "insufficient_evidence");
    assert.equal(none.evidence.length, 0);
    assert.equal(none.sources.length, 0);
  });

  it("builds literature body without patient fields", () => {
    const body = literatureRequestBody("agentes conversacionais");
    assert.deepEqual(body, { query: "agentes conversacionais", top_k: 5 });
    assert.equal("patientId" in body, false);
  });
});
