import assert from "node:assert/strict";
import test from "node:test";
import { normalizeEmotionProvenance } from "./emotionService.js";

test("normalizeEmotionProvenance accepts schema_version 1", () => {
  const normalized = normalizeEmotionProvenance({
    schema_version: 1,
    model_source: "baseline_tfidf",
    model_profile: "baseline-tfidf",
    raw: { emotion: "alegria", confidence: 0.45 },
    final: { emotion: "tristeza", confidence: 0.35 },
    heuristics: {
      applied: true,
      label_changed: true,
      confidence_changed: true,
      rule_id: "R7_negative_polarity_veto",
      triggers_matched: [{ trigger: "x", start: 0, end: 1, basis: "normalized" }],
      polarity_score_used: -0.42,
    },
    sub_emotion: { id: "desanimo", source: "keyword_match" },
  });
  assert.equal(normalized.schema_version, 1);
  assert.equal(normalized.heuristics.rule_id, "R7_negative_polarity_veto");
  assert.equal(normalized.heuristics.triggers_matched[0].trigger, "x");
  assert.equal(normalized.sub_emotion.source, "keyword_match");
  assert.equal(normalized.heuristics.rule_variant, undefined);
});

test("normalizeEmotionProvenance keeps optional rule_variant and word-boundary basis", () => {
  const normalized = normalizeEmotionProvenance({
    schema_version: 1,
    model_source: "baseline_tfidf",
    model_profile: "baseline-tfidf",
    raw: { emotion: "neutro", confidence: 0.4 },
    final: { emotion: "nojo", confidence: 0.85 },
    heuristics: {
      applied: true,
      label_changed: true,
      confidence_changed: true,
      rule_id: "R4_disgust",
      rule_variant: "r4_v1_revised",
      triggers_matched: [
        { trigger: "repulsa", start: 6, end: 13, basis: "normalized_word_boundary" },
      ],
      polarity_score_used: null,
    },
    sub_emotion: { id: null, source: "default_primary" },
  });
  assert.equal(normalized.heuristics.rule_variant, "r4_v1_revised");
  assert.equal(normalized.heuristics.triggers_matched[0].basis, "normalized_word_boundary");
});

test("normalizeEmotionProvenance keeps optional heuristic_profile metadata", () => {
  const normalized = normalizeEmotionProvenance({
    schema_version: 1,
    model_source: "baseline_tfidf",
    model_profile: "baseline-tfidf",
    heuristic_profile: "revised_r134",
    heuristic_revisions: { r1: "revised", r3: "revised", r4: "revised", r5: "original" },
    raw: { emotion: "neutro", confidence: 0.4 },
    final: { emotion: "raiva", confidence: 0.88 },
    heuristics: {
      applied: true,
      label_changed: true,
      confidence_changed: true,
      rule_id: "R1_hostility",
      rule_variant: "r1_v1_revised",
      triggers_matched: [],
      polarity_score_used: null,
    },
    sub_emotion: { id: null, source: "default_primary" },
  });
  assert.equal(normalized.heuristic_profile, "revised_r134");
  assert.equal(normalized.heuristic_revisions.r1, "revised");
  assert.equal(normalized.heuristic_revisions.r5, "original");
});

test("normalizeEmotionProvenance returns null for legacy / invalid", () => {
  assert.equal(normalizeEmotionProvenance(null), null);
  assert.equal(normalizeEmotionProvenance({ schema_version: 2 }), null);
  assert.equal(normalizeEmotionProvenance({ raw: { emotion: "alegria" } }), null);
});

test("normalizeEmotionProvenance does not invent triggers", () => {
  const normalized = normalizeEmotionProvenance({
    schema_version: 1,
    model_source: "baseline_tfidf",
    model_profile: "baseline-tfidf",
    raw: { emotion: "neutro", confidence: 0.5 },
    final: { emotion: "neutro", confidence: 0.5 },
    heuristics: {
      applied: false,
      label_changed: false,
      confidence_changed: false,
      rule_id: null,
      triggers_matched: [null, { foo: 1 }, { trigger: "raiva", start: 2, end: 7, basis: "normalized" }],
      polarity_score_used: null,
    },
    sub_emotion: { id: null, source: "default_primary" },
  });
  assert.equal(normalized.heuristics.triggers_matched.length, 1);
  assert.equal(normalized.heuristics.triggers_matched[0].trigger, "raiva");
});
