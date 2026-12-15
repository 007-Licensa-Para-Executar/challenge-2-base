import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  TEMPORAL_TIMEZONE,
  aggregateTemporalEntries,
  bucketKeyForDay,
  bucketProportion,
  entryCalendarDay,
  mondayOfDay,
  normalizeEmotionKey,
  normalizeMacroKey,
} from "../app/psicologa/temporalAggregation.js";
import { findOccurrenceForEntry } from "../app/psicologa/temporalEntryFocus.js";

/** 2024-01-15 15:00 America/Sao_Paulo ≈ 2024-01-15 18:00 UTC */
const DAY_A = Date.UTC(2024, 0, 15, 18, 0, 0);
/** Same SP calendar week (Mon 15) */
const DAY_A2 = Date.UTC(2024, 0, 16, 18, 0, 0);
/** Next week Monday 22 */
const DAY_B = Date.UTC(2024, 0, 22, 18, 0, 0);
/** February — empty January 29 week when filling */
const DAY_C = Date.UTC(2024, 1, 5, 18, 0, 0);

describe("temporalAggregation contract", () => {
  it("uses America/Sao_Paulo calendar day", () => {
    assert.equal(TEMPORAL_TIMEZONE, "America/Sao_Paulo");
    assert.equal(entryCalendarDay(DAY_A), "2024-01-15");
  });

  it("groups week by Monday and month by YYYY-MM", () => {
    assert.equal(mondayOfDay("2024-01-17"), "2024-01-15");
    assert.equal(bucketKeyForDay("2024-01-17", "week"), "2024-01-15");
    assert.equal(bucketKeyForDay("2024-01-17", "month"), "2024-01");
  });

  it("normalizes missing emotion/macro to sem_classificacao", () => {
    assert.equal(normalizeEmotionKey({}), "sem_classificacao");
    assert.equal(normalizeMacroKey({}), "sem_classificacao");
    assert.equal(
      normalizeMacroKey({ agent1: { macro_tema_validado: "Desempenho" } }),
      "desempenho",
    );
  });

  it("aggregates week counts, multi-entry same bucket, and empty gaps", () => {
    const entries = [
      {
        id: "1",
        created_at: DAY_A,
        primary_emotion: "Tristeza",
        theme_macro: "Desempenho",
      },
      {
        id: "2",
        created_at: DAY_A2,
        primary_emotion: "Alegria",
        theme_macro: "Desempenho",
      },
      {
        id: "3",
        created_at: DAY_B,
        primary_emotion: "Tristeza",
        theme_macro: "Relacionamentos",
      },
      {
        id: "4",
        created_at: DAY_C,
        primary_emotion: "",
        theme_macro: null,
      },
    ];

    const week = aggregateTemporalEntries(entries, { grain: "week", fillEmpty: true });
    assert.equal(week.totals.entries, 4);
    assert.equal(week.totals.byEmotion.tristeza, 2);
    assert.equal(week.totals.byEmotion.alegria, 1);
    assert.equal(week.totals.byEmotion.sem_classificacao, 1);
    assert.equal(week.totals.byMacro.desempenho, 2);
    assert.equal(week.totals.byMacro.relacionamentos, 1);
    assert.equal(week.totals.byMacro.sem_classificacao, 1);

    const first = week.buckets.find((b) => b.key === "2024-01-15");
    assert.equal(first.entryCount, 2);
    assert.deepEqual(first.entryIds.sort(), ["1", "2"]);

    const emptyish = week.buckets.filter((b) => b.entryCount === 0);
    assert.ok(emptyish.length >= 1, "should fill empty weeks between first and last");

    const month = aggregateTemporalEntries(entries, { grain: "month", fillEmpty: true });
    assert.equal(month.buckets.length, 2);
    assert.equal(month.buckets[0].key, "2024-01");
    assert.equal(month.buckets[0].entryCount, 3);
    assert.equal(month.buckets[1].key, "2024-02");
    assert.equal(month.buckets[1].entryCount, 1);

    assert.equal(bucketProportion(1, 2), 0.5);
    assert.equal(bucketProportion(1, 0), 0);
    assert.equal(week.contract.clinicalInference, false);
  });

  it("integrity: sum of bucket entryCounts equals totals.entries", () => {
    const entries = [
      { id: "a", created_at: DAY_A, primary_emotion: "Raiva", theme_macro: "X" },
      { id: "b", created_at: DAY_B, primary_emotion: "Raiva", theme_macro: "Y" },
    ];
    const agg = aggregateTemporalEntries(entries, { grain: "week" });
    const sum = agg.buckets.reduce((n, b) => n + b.entryCount, 0);
    assert.equal(sum, agg.totals.entries);
    const emoSum = Object.values(agg.totals.byEmotion).reduce((n, v) => n + v, 0);
    const macroSum = Object.values(agg.totals.byMacro).reduce((n, v) => n + v, 0);
    assert.equal(emoSum, agg.totals.entries);
    assert.equal(macroSum, agg.totals.entries);
  });
});

describe("temporalEntryFocus", () => {
  it("finds ring2 occurrence when present", () => {
    const entry = { id: "e1", theme_macro: "desempenho", text: "olá" };
    const geometry = {
      ring2: [
        {
          key: "sub-1",
          parentId: "desempenho",
          occurrences: [{ occurrenceId: "e1::s", entry }],
        },
      ],
    };
    const hit = findOccurrenceForEntry(geometry, entry);
    assert.equal(hit.themeId, "desempenho");
    assert.equal(hit.subtopicKey, "sub-1");
    assert.equal(hit.occurrence.occurrenceId, "e1::s");
  });

  it("builds fallback occurrence for legacy entries without subtema", () => {
    const entry = {
      id: "legacy",
      theme_macro: "outros",
      text: "registro legado sem subtema",
      primary_emotion: "neutro",
    };
    const hit = findOccurrenceForEntry({ ring2: [] }, entry);
    assert.equal(hit.themeId, "outros");
    assert.equal(hit.subtopicKey, null);
    assert.equal(hit.occurrence.entry.id, "legacy");
    assert.ok(hit.occurrence.primarySpan.quote_text.includes("legado"));
  });
});
