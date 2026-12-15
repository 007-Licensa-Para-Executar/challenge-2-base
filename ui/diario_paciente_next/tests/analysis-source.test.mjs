import assert from "node:assert/strict";
import test from "node:test";

/** Espelha a lógica de hasCurrentThemeAnalysis em paciente/[id]/route.js */
function hasCurrentThemeAnalysis(source) {
  const value = String(source || "");
  return value.startsWith("theme_mlp:") || value.startsWith("theme_mlp_primary_v1");
}

test("analysis_source atual theme_mlp:… não exige reprocessamento", () => {
  assert.equal(hasCurrentThemeAnalysis("theme_mlp:theme-v2-balanced+estrutural"), true);
  assert.equal(hasCurrentThemeAnalysis("theme_mlp:v1+estrutural"), true);
  assert.equal(hasCurrentThemeAnalysis("theme_mlp:v1+agent1_ollama:qwen3:4b"), true);
});

test("analysis_source legado theme_mlp_primary_v1 permanece válido", () => {
  assert.equal(hasCurrentThemeAnalysis("theme_mlp_primary_v1"), true);
  assert.equal(hasCurrentThemeAnalysis("theme_mlp_primary_v1+extra"), true);
});

test("fontes ausentes ou estranhas ainda pedem análise", () => {
  assert.equal(hasCurrentThemeAnalysis(""), false);
  assert.equal(hasCurrentThemeAnalysis(null), false);
  assert.equal(hasCurrentThemeAnalysis("demo_sintetico_mlp+agent1"), false);
});
