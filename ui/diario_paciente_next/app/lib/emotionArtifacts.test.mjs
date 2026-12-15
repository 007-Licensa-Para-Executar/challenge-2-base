import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const here = path.dirname(fileURLToPath(import.meta.url));
const {
  emotionPublicStatus,
  labelForEmotionDir,
  resolveEmotionArtifactPaths,
  validateEmotionArtifacts,
} = await import(path.join(here, "emotionArtifacts.js"));

test("default emotion profile allows contingency without joblib", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "emotion-art-"));
  fs.mkdirSync(path.join(root, "dist"));
  const paths = resolveEmotionArtifactPaths(root, {});
  assert.equal(paths.selected, "default");
  assert.equal(paths.configuredExplicitly, false);
  assert.equal(paths.allowsContingencyFallback, true);
  const status = emotionPublicStatus({ ...process.env, REPO_ROOT: root });
  // emotionPublicStatus uses resolveRepoRoot unless we pass env with only profile —
  // call resolve + validate locally instead for isolation
  assert.equal(paths.selected, "default");
});

test("baseline_tfidf requires joblib and does not fall back", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "emotion-art-"));
  fs.mkdirSync(path.join(root, "dist", "emotion-v2", "baseline_tfidf"), { recursive: true });
  fs.writeFileSync(path.join(root, "dist", "emotion_classifier.joblib"), "legacy");
  const paths = resolveEmotionArtifactPaths(root, { EMOTION_MODEL_PROFILE: "baseline_tfidf" });
  assert.equal(paths.selected, "baseline-tfidf");
  assert.equal(paths.configuredExplicitly, true);
  assert.throws(() => validateEmotionArtifacts(paths), /Não há fallback silencioso/);
});

test("invalid emotion profile throws", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "emotion-art-"));
  assert.throws(
    () => resolveEmotionArtifactPaths(root, { EMOTION_MODEL_PROFILE: "sbert" }),
    /EMOTION_MODEL_PROFILE inválido/,
  );
});

test("label for baseline dir", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "emotion-art-"));
  assert.equal(
    labelForEmotionDir(path.join(root, "dist/emotion-v2/baseline_tfidf"), root),
    "baseline-tfidf",
  );
});

test("baseline ready when joblib present", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "emotion-art-"));
  const dir = path.join(root, "dist", "emotion-v2", "baseline_tfidf");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "emotion_classifier.joblib"), "x");
  const paths = resolveEmotionArtifactPaths(root, { EMOTION_MODEL_PROFILE: "baseline_tfidf" });
  const validated = validateEmotionArtifacts(paths);
  assert.equal(validated.ready, true);
});
