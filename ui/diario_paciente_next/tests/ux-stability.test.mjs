import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatMentionCount, formatReportCount } from "../app/psicologa/formatCountLabel.js";
import { normalizeDiaryRagResult } from "../app/psicologa/ragResultNormalize.js";
import { aggregateTemporalEntries } from "../app/psicologa/temporalAggregation.js";

describe("formatCountLabel", () => {
  it("pluralizes menção correctly", () => {
    assert.equal(formatMentionCount(0), "0 menções");
    assert.equal(formatMentionCount(1), "1 menção");
    assert.equal(formatMentionCount(2), "2 menções");
  });

  it("pluralizes relato correctly", () => {
    assert.equal(formatReportCount(0), "0 relatos");
    assert.equal(formatReportCount(1), "1 relato");
    assert.equal(formatReportCount(40), "40 relatos");
  });
});

describe("normalizeDiaryRagResult", () => {
  it("fills entry_id from record_id and keeps empty sources for diary", () => {
    const out = normalizeDiaryRagResult({
      status: "ok",
      evidence: [
        {
          record_id: "entry-1",
          entry_id: null,
          quote: "trecho real",
          source_title: "Diário",
        },
      ],
    });
    assert.equal(out.evidence[0].entry_id, "entry-1");
    assert.deepEqual(out.sources, []);
    assert.equal(out.evidence[0].quote, "trecho real");
  });

  it("does not invent evidence when status ok has none", () => {
    const out = normalizeDiaryRagResult({
      status: "ok",
      answer: "Trechos recuperados [abc]",
      evidence: [],
    });
    assert.deepEqual(out.evidence, []);
    assert.deepEqual(out.sources, []);
  });

  it("does not map report- record_id into entry_id", () => {
    const out = normalizeDiaryRagResult({
      status: "ok",
      evidence: [{ record_id: "report-1-1", entry_id: null, quote: "do relatório" }],
    });
    assert.equal(out.evidence[0].entry_id, null);
  });
});

describe("timeline multi-period integrity", () => {
  it("aggregates entries across weeks with empty gaps", () => {
    const day = (y, m, d) => Date.UTC(y, m - 1, d, 18, 0, 0);
    const entries = [
      { id: "1", created_at: day(2026, 11, 3), primary_emotion: "medo", theme_macro: "fisico" },
      { id: "2", created_at: day(2026, 11, 10), primary_emotion: "alegria", theme_macro: "vinculos" },
      { id: "3", created_at: day(2026, 11, 24), primary_emotion: "tristeza", theme_macro: "fisico" },
    ];
    const agg = aggregateTemporalEntries(entries, { grain: "week", fillEmpty: true });
    assert.ok(agg.buckets.length >= 3);
    assert.equal(agg.totals.entries, 3);
    const empty = agg.buckets.filter((b) => b.entryCount === 0);
    assert.ok(empty.length >= 1);
  });
});
