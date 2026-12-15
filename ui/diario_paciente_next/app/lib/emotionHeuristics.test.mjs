import assert from "node:assert/strict";
import test from "node:test";
import {
  emotionHeuristicPublicStatus,
  resolveEmotionHeuristicProfile,
} from "./emotionHeuristics.js";

test("default without profile uses individual flags", () => {
  const cfg = resolveEmotionHeuristicProfile({});
  assert.equal(cfg.profile, "default");
  assert.equal(cfg.r1, "original");
  assert.equal(cfg.r3, "original");
  assert.equal(cfg.r4, "original");
});

test("profile original forces all original", () => {
  const cfg = resolveEmotionHeuristicProfile({ EMOTION_HEURISTIC_PROFILE: "original" });
  assert.equal(cfg.profile, "original");
  assert.equal(cfg.r1, "original");
});

test("profile revised_r134 forces R1/R3/R4 revised but leaves R5 original", () => {
  const cfg = resolveEmotionHeuristicProfile({ EMOTION_HEURISTIC_PROFILE: "revised_r134" });
  assert.equal(cfg.profile, "revised_r134");
  assert.equal(cfg.r1, "revised");
  assert.equal(cfg.r3, "revised");
  assert.equal(cfg.r4, "revised");
  assert.equal(cfg.r5, "original");
});

test("EMOTION_R5_REVISION is independent of revised_r134", () => {
  const cfg = resolveEmotionHeuristicProfile({
    EMOTION_HEURISTIC_PROFILE: "revised_r134",
    EMOTION_R5_REVISION: "revised",
  });
  assert.equal(cfg.r1, "revised");
  assert.equal(cfg.r5, "revised");
});

test("invalid EMOTION_R5_REVISION errors", () => {
  assert.throws(
    () => resolveEmotionHeuristicProfile({ EMOTION_R5_REVISION: "nope" }),
    /EMOTION_R5_REVISION inválido/,
  );
});

test("individual flags work without profile", () => {
  const cfg = resolveEmotionHeuristicProfile({ EMOTION_R4_REVISION: "revised" });
  assert.equal(cfg.profile, "default");
  assert.equal(cfg.r4, "revised");
  assert.equal(cfg.r1, "original");
});

test("conflict profile vs individual flag", () => {
  assert.throws(
    () =>
      resolveEmotionHeuristicProfile({
        EMOTION_HEURISTIC_PROFILE: "revised_r134",
        EMOTION_R1_REVISION: "original",
      }),
    /Conflito heurístico/,
  );
});

test("unknown profile errors", () => {
  assert.throws(
    () => resolveEmotionHeuristicProfile({ EMOTION_HEURISTIC_PROFILE: "nope" }),
    /desconhecido/,
  );
});

test("public status surfaces ready heuristics without paths", () => {
  const st = emotionHeuristicPublicStatus({ EMOTION_HEURISTIC_PROFILE: "revised_r134" });
  assert.equal(st.selected, "revised_r134");
  assert.equal(st.r1, "revised");
  assert.equal(st.ready, true);
  assert.equal(st.compatible, true);
  assert.equal(st.error, undefined);
});
