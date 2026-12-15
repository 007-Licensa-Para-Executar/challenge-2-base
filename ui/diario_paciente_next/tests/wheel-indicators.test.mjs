import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  DIARY_POLARITY_SCOPE,
  buildImpactBenchGradientStops,
  buildSunburstGeometry,
  countValences,
  getValenceStatus,
  lexicalDivergenceNote,
  polarityToHealthRatio,
} from "../app/psicologa/wheelMath.js";

const CLINICAL_CLAIMS = ["Atenção clínica", "Bem-estar", "diagnóstico automático", "Alerta"];

function assertExperimental(status) {
  for (const claim of CLINICAL_CLAIMS) {
    assert.equal(status.label.includes(claim), false, status.label);
  }
  assert.equal(status.description.includes("diagnóstico") || status.description.includes("experimental"), true);
  assert.equal(status.label.length > 0, true);
  assert.equal(status.description.length > 0, true);
}

test("polaridade -0.30 com VADER neutro e sem risco não vira alerta clínico", () => {
  const status = getValenceStatus(-0.3, false);
  assert.equal(status.key, "negative");
  assert.equal(status.label, "Polaridade negativa estimada");
  assert.equal(status.badgeClass, "badgeModerate");
  assertExperimental(status);
  const note = lexicalDivergenceNote(-0.3, { nlp_score: 0, nlp_polaridade: "NEUTRO" });
  assert.match(note, /0\.00/);
  assert.match(note, /NEUTRO/);
  assert.match(note, /não substitui a outra|Nenhuma das duas/);
});

test("polaridade -0.29 sem risco permanece neutra ou mista", () => {
  const status = getValenceStatus(-0.29, false);
  assert.equal(status.key, "mixed");
  assert.equal(status.label, "Polaridade neutra ou mista");
  assert.equal(lexicalDivergenceNote(-0.29, { nlp_score: 0, nlp_polaridade: "NEUTRO" }), "");
});

test("risco textual pede revisão e não usa a polaridade como diagnóstico", () => {
  const status = getValenceStatus(-0.7, true);
  assert.equal(status.key, "review");
  assert.equal(status.label, "Indício textual — revisar");
  assert.equal(status.badgeClass, "badgeCritical");
  assert.match(status.description, /não é diagnóstico/i);
  assert.equal(status.label.includes("Atenção clínica"), false);
});

test("polaridade 0.85 com VADER neutro mostra divergência e não diz bem-estar", () => {
  const status = getValenceStatus(0.85, false);
  assert.equal(status.key, "positive");
  assert.equal(status.label, "Polaridade positiva estimada");
  const note = lexicalDivergenceNote(0.85, { nlp_score: 0, nlp_polaridade: "NEUTRO" });
  assert.match(note, /0\.85/);
  assert.match(note, /NEUTRO/);
});

test("polaridade 0.00 e validação neutra não inventam divergência", () => {
  const status = getValenceStatus(0, false);
  assert.equal(status.key, "mixed");
  assert.equal(lexicalDivergenceNote(0, { nlp_score: 0, nlp_polaridade: "NEUTRO" }), "");
});

test("a polaridade do diário não é recalculada a partir do trecho", () => {
  const diary = getValenceStatus(-0.3, false);
  const quoteWouldBeNeutral = getValenceStatus(0, false);
  assert.notEqual(diary.key, quoteWouldBeNeutral.key);
  assert.match(DIARY_POLARITY_SCOPE, /diário completo/);
  assert.match(DIARY_POLARITY_SCOPE, /trecho citado/);
});

test("contadores separam polaridade e indício textual", () => {
  const counts = countValences([
    { polarity_score: -0.3, agent1: { indicio_textual_risco: "nao_identificado" } },
    { polarity_score: -0.29 },
    // is_risk_emotion sozinho NÃO conta como indício textual
    { polarity_score: -0.7, is_risk_emotion: true },
    // presente legado sem evidência no texto NÃO conta
    {
      polarity_score: -0.7,
      text: "Hoje organizei meus arquivos e arrumei minha mesa.",
      agent1: { indicio_textual_risco: "presente" },
    },
    // presente + evidência textual conta
    {
      polarity_score: -0.7,
      text: "Não aguento mais e quero acabar com tudo.",
      agent1: { indicio_textual_risco: "presente" },
    },
    { polarity_score: 0.85, agent1: { validation: { nlp_score: 0, nlp_polaridade: "NEUTRO" } } },
    { polarity_score: 0 },
  ]);
  assert.deepEqual(counts, { positive: 1, neutral: 2, negative: 4, review: 1 });
});

test("a cor do arco continua sendo escala de polaridade", () => {
  assert.equal(polarityToHealthRatio(-0.3), 0.35);
  const stops = buildImpactBenchGradientStops(0.35, true);
  assert.equal(stops.at(-1).color, "rgb(226, 98, 98)");
  const positive = buildImpactBenchGradientStops(polarityToHealthRatio(0.85), true);
  assert.match(positive[0].color, /57, 176, 100|rgb\(57, 176, 100\)/);
});

test("polaridade verdadeiramente neutra não pinta coral/vermelho", () => {
  const hr = polarityToHealthRatio(0);
  assert.equal(hr, 0.5);
  const stops = buildImpactBenchGradientStops(hr, true);
  const joined = stops.map((s) => s.color).join(" ");
  assert.match(joined, /168, 178, 186|190, 196, 202|176, 184, 192/);
  assert.equal(/233, 128, 128|224, 92, 92|226, 98, 98/.test(joined), false);
  assert.equal(getValenceStatus(0, false).key, "mixed");
});

test("a geometria do tema usa os mesmos cortes e preserva a navegação", () => {
  const geometry = buildSunburstGeometry(
    {
      macrotemas: [
        {
          macro_tema: "desempenho",
          mencoes: 1,
          peso_total: 1,
          polaridade_media: -0.3,
          subtemas: [{ nome: "desempenho", mencoes: 1, peso_total: 1, polaridade_media: -0.3 }],
        },
      ],
    },
    [
      {
        id: "97c3f150",
        theme_macro: "desempenho",
        polarity_score: -0.3,
        text: "trecho citado",
        agent1: {
          macro_tema_validado: "desempenho",
          indicio_textual_risco: "nao_identificado",
          validation: { nlp_score: 0, nlp_polaridade: "NEUTRO" },
          subtemas: [{ nome: "desempenho", descricao: "Gatilhos acadêmicos", evidencias: [{ quote_text: "para a prova" }] }],
        },
      },
    ],
  );
  assert.equal(geometry.ring1[0].label, "Trabalho, Estudos e Finanças");
  assert.equal(geometry.ring1[0].counts.negative, 1);
  assert.equal(geometry.ring1[0].counts.review, 0);
  assert.equal(geometry.ring2[0].label, "desempenho");
  assert.equal(geometry.ring2[0].occurrences[0].primarySpan.quote_text, "para a prova");
  assert.equal(getValenceStatus(geometry.ring2[0].polarity, false).label, "Polaridade negativa estimada");
});

test("os rótulos visíveis não chamam polaridade experimental de alerta clínico", () => {
  const files = [
    "app/psicologa/DrillDownPanel.jsx",
    "app/psicologa/ImpactBenchSunburst.jsx",
    "app/psicologa/SecondaryViews.jsx",
  ];
  const source = files
    .map((file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8"))
    .join("\n");
  assert.doesNotMatch(source, /Polaridade estimada pelo Agente 1/);
  assert.doesNotMatch(source, /DIARY_POLARITY_SCOPE/);
  assert.equal(source.includes("Atenção clínica"), false);
  assert.equal(source.includes("Polaridade (NLP)"), false);
  assert.equal(source.includes("negativos/alerta"), false);
  assert.equal(source.includes("Sofrimento / Alerta"), false);
  assert.equal(source.includes("Bem-estar / Florescimento"), false);
});
