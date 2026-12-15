import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  MACRO_LITERATURE_PROMPTS,
  PORTAL_EXTRACTIVE_SHORTCUTS,
  buildDiaryRagSourceTitle,
  buildMacroLiteratureAskSeed,
  buildOccurrenceAskSeed,
  classifyDiaryEvidenceKind,
  evidenceKindLabel,
  resolveMacroLiteratureKey,
} from "../app/psicologa/copilotContextSeed.js";

describe("copilotContextSeed", () => {
  it("builds a question that separates patient quote from estimates", () => {
    const seed = buildOccurrenceAskSeed(
      {
        subtopicName: "Cobrança de metas",
        originalSubtopicName: "Cobrança de metas",
        primarySpan: {
          quote_text: "Não aguentei a reunião de resultados.",
          start_char: 0,
          end_char: 34,
        },
        entry: {
          theme_macro: "Trabalho",
          primary_emotion: "medo",
          polarity_score: -0.55,
        },
      },
      { days: "30", macroLabel: "Trabalho" },
    );
    assert.match(seed.question, /Trecho escrito pelo paciente/);
    assert.match(seed.question, /Não aguentei a reunião de resultados/);
    assert.match(seed.question, /Contexto computacional/);
    assert.match(seed.question, /emoção estimada=medo/);
    assert.match(seed.question, /evidência for insuficiente/);
    assert.equal(seed.evidence, null);
  });

  it("returns empty question without quote", () => {
    const seed = buildOccurrenceAskSeed({ entry: {}, primarySpan: {} });
    assert.equal(seed.question, "");
  });

  it("labels diary vs report evidence", () => {
    assert.equal(classifyDiaryEvidenceKind({ source_title: "Diário do paciente · tema estimado: Trabalho" }), "diary_quote");
    assert.equal(classifyDiaryEvidenceKind({ source_title: "Relatório pós-consulta: nota.pdf" }), "clinical_report");
    assert.equal(evidenceKindLabel("literature"), "Literatura científica");
  });

  it("keeps estimates only in RAG source title", () => {
    const title = buildDiaryRagSourceTitle({
      theme_macro: "Família",
      primary_emotion: "tristeza",
      polarity_score: -0.4,
    });
    assert.match(title, /^Diário do paciente/);
    assert.match(title, /tema estimado: Família/);
    assert.match(title, /emoção estimada: tristeza/);
    assert.doesNotMatch(title, /paciente escreveu/);
  });

  it("exposes portal shortcuts for theme/emotion/work questions", () => {
    assert.ok(PORTAL_EXTRACTIVE_SHORTCUTS.length >= 3);
    assert.ok(PORTAL_EXTRACTIVE_SHORTCUTS.every((item) => item.label && item.prompt));
  });

  it("builds literature seeds per macrotema without diagnosis", () => {
    const keys = ["autopercepcao", "vinculos", "desempenho", "fisico", "rupturas", "outros"];
    assert.deepEqual(Object.keys(MACRO_LITERATURE_PROMPTS).sort(), [...keys].sort());
    for (const key of keys) {
      const seed = buildMacroLiteratureAskSeed(key, { label: key });
      assert.equal(seed.mode, "literature");
      assert.ok(seed.question.length > 20);
      assert.match(seed.question, /sem formular diagnóstico|Refine o tema/i);
      assert.equal(seed.autoSubmit, key !== "outros");
    }
    assert.equal(resolveMacroLiteratureKey("trabalho"), "desempenho");
    assert.equal(resolveMacroLiteratureKey("luto"), "rupturas");
    const outros = buildMacroLiteratureAskSeed("outros_indeterminado");
    assert.equal(outros.autoSubmit, false);
    assert.match(outros.disclaimer, /estimativa|estimado/i);
  });
});
