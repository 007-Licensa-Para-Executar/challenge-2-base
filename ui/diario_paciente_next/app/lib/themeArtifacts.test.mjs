import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const {
  labelForThemeDir,
  resolveThemeArtifactPaths,
  validateThemeArtifacts,
  themePublicStatus,
} = await import(path.join(here, "themeArtifacts.js"));

test("default selection is v1", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "theme-art-"));
  fs.mkdirSync(path.join(root, "dist"));
  fs.writeFileSync(path.join(root, "dist", "best_theme_mlp.pt"), "x");
  fs.writeFileSync(path.join(root, "dist", "theme_embedder.joblib"), "y");
  const paths = resolveThemeArtifactPaths(root, {});
  assert.equal(paths.selected, "v1");
  assert.equal(paths.configuredExplicitly, false);
  assert.ok(validateThemeArtifacts(paths).ready);
});

test("v2_balanced does not fall back to v1", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "theme-art-"));
  fs.mkdirSync(path.join(root, "dist", "theme-v2", "balanced"), { recursive: true });
  fs.writeFileSync(path.join(root, "dist", "best_theme_mlp.pt"), "v1");
  fs.writeFileSync(path.join(root, "dist", "theme_embedder.joblib"), "v1e");
  fs.writeFileSync(
    path.join(root, "dist", "theme-v2", "balanced", "best_theme_mlp.pt"),
    "v2",
  );
  const paths = resolveThemeArtifactPaths(root, { THEME_MODEL_PROFILE: "v2_balanced" });
  assert.equal(paths.selected, "theme-v2-balanced");
  assert.throws(() => validateThemeArtifacts(paths), /fallback automático/);
});

test("label for known dirs", () => {
  const root = "/tmp/repo";
  assert.equal(labelForThemeDir(path.join(root, "dist"), root), "v1");
  assert.equal(
    labelForThemeDir(path.join(root, "dist/theme-v2/balanced"), root),
    "theme-v2-balanced",
  );
});
