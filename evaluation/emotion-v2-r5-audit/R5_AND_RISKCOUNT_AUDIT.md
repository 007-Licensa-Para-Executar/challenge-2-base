# Auditoria R5 + contrato semântico de `riskCount`

**Escopo:** somente auditoria e planejamento.  
**Sem** alteração de R1–R7, thresholds, theme, polaridade, risco textual, SQLite, frontend, branch ou cutover.

Artefatos:
- `r5_dev_cases_v1.json` / `FROZEN` / `R5_MANIFEST.json`
- `r5_audit_metrics.json`
- Hash do pacote: `2f1c8910341c481c6edaf4061fdc1e13fb95239c4a12892468e32f9709af8284`

Inferência da bateria R5: **Python isolado** (`baseline_tfidf` + `revised_r134`), **sem escrita** no SQLite.

---

## 1. Diagnóstico R5

### Implementação (`models/emotion_predictor.py`)

| Aspecto | Comportamento atual |
|---|---|
| ID | `R5_assessment_anxiety` |
| Ativação | `elif anxiety_hits:` após R1→R2→R3→R4 |
| Gatilhos | `ASSESSMENT_ANXIETY_TRIGGERS` (40 strings) — ver lista abaixo |
| Match | `_match_triggers_with_spans`: **substring** em texto normalizado (`basis: "normalized"`), **sem** limite de palavra |
| Negação | **Nenhuma** (diferente de R1/R3/R4 revised) |
| Citação alheia | **Nenhuma** filtragem |
| Contexto emocional | **Não exige** medo/ansiedade no texto além do gatilho lexical |
| Prioridade | 5ª na cadeia elif; R1/R2/R3/R4 interceptam antes |
| Efeito | `effective_primary = "medo"`; `effective_conf = max(raw, 0.88)`; `rel = max(raw_rel, 1.85)` |
| Variante | Sem `rule_variant` (R5 permanece “original”) |
| Proveniência | `heuristics.applied`, `rule_id`, `triggers_matched`, `confidence_changed` / `label_changed`; perfil conjunto só em R1/R3/R4 |

### Lista completa de gatilhos

`prova`, `provas`, `exame`, `exames`, `teste`, `testes`, `concurso`, `entrevista`, `prazo`, `cirurgia`, `resultado de exame`, `diagnostico`/`diagnóstico`, `vou ter prova`, `ter prova`, `dia de prova`, `ansioso`/`ansiosa`, `ansiedade`, `apavorado`/`apavorada`, `pânico`/`panico`, `crise de panico`/`crise de pânico`, `coracao disparou`/`coração disparou`, `coracao disparado`/`coração disparado`, `falta de ar`, `insonia`/`insônia`, `angustia`/`angústia`, `inseguro`/`insegura`, `inseguranca`/`insegurança`.

### Lacunas estruturais (frente a R1/R3/R4 revised)

1. Substring sem word-boundary → `prova`∈`comprovantes`, `teste`∈`testei`.
2. Gatilhos administrativos isolados (`prazo`, `exame`, `diagnostico`, `concurso`) forçam medo sem afeto.
3. Sem negação / citação.
4. Boost para ≥0,88 mesmo quando a rede previa neutro/alegria com confiança moderada.

---

## 2. Causa dos erros N03 / N06 (piloto)

Textos do piloto (congelados):

| Caso | Texto | Rede (raw) | Final | Regra |
|---|---|---|---|---|
| **N03** | “…conferi os **comprovantes** no e-mail.” | **neutro** | **medo** | R5 |
| **N06** | “…**testei** se o carregador…” | **neutro** | **medo** | R5 |

**Spans confirmados (substring):**
- N03 → trigger `prova` dentro de `comprovantes`
- N06 → trigger `teste` dentro de `testei`

**Diferenciação:**
- Erro da **rede:** não — raw já era `neutro` (adequado).
- Erro da **R5:** sim — introduziu medo + reforço de confiança (≥0,88).

**S02** (piloto): “antes do **prazo** anunciado” → R5 por gatilho `prazo` literal (não substring acidental); rede neutro → medo. Também erro de R5, não da rede.

---

## 3. Bateria de desenvolvimento R5

24 casos inéditos (`R5D01`–`R5D24`), categorias pedidas cobertas:
medo avaliativo, ansiedade/provas, prazos, prova concluída, exame rotina vs exame com medo, prazo neutro, planejamento/`teste`, negação, citação, ambíguo, misto, substrings tipo N03/N06, cirurgia/pânico, diagnóstico neutro, prioridade R1/R3/R4, alegria+exame, controle sem gatilho.

Rótulos congelados **antes** da inferência (`FROZEN`).

---

## 4. Métricas R5 (bateria de auditoria)

| Métrica | Valor |
|---|---|
| n | 24 |
| Oportunidades rotuladas (`opportunity`) | 9 |
| Hits lexicais (substring) | 23 |
| Disparos efetivos R5 | 20 |
| TP / FP / FN / TN (vs `r5_should_fire`) | 9 / **11** / 0 / 4 |
| **Precision** | **0,45** |
| **Recall** | **1,00** |
| Acerto emoção final (lista aceitável) | 66,7% |
| Boosts de confiança em disparos R5 | 16 |
| Erros com conf. final ≥ 0,85 | 8 (todos R5) |
| Interceptações R1/R3/R4 (lexical R5 presente) | R5D19 R1, R5D20 R3, R5D21 R4 |
| R5 corrige a rede (TP) | 5 (ex.: R5D01, R5D04, R5D16) |
| R5 introduz FP / erro | 11 (incl. R5D14/15 = N03/N06-like) |

**Leitura:** R5 é **muito sensível** (recall alto) e **pouco precisa** (precision 0,45). Não otimizar a bateria a partir destes números nesta etapa.

---

## 5. Casos corretos e incorretos (amostra)

**Corretos (R5 TP):** R5D01–04, R5D07, R5D13, R5D16–17, R5D23.  
**FP claros (rede neutro/alegria → medo):** R5D05, R5D06, R5D08, R5D09, R5D14, R5D15, R5D18, R5D22.  
**Prioridade R134 OK:** R5D19–21.  
**Controle sem gatilho:** R5D24 neutro OK.  
**Negação/citação:** R5D10/11 ainda disparam R5 (sem filtro).

---

## 6. Análise de confiança

- Padrão: `max(raw, 0.88)` quando R5 aplica.
- Em FP, confiança sobe de ~0,5–0,7 (neutro) para **0,88**, gerando **erros de alta confiança** (mesmo padrão N03/N06/S02).
- Quando a rede já prevê medo alto (R5D02/03/07/17), o boost é nulo ou irrelevante — R5 só “carimba” a regra.

---

## 7. Mapa de `riskCount`

| Origem | Definição real | Nome atual |
|---|---|---|
| `listarPacientesDoPortal` SQL (`_database.js`) | `SUM(is_risk_emotion = 1)` | **`riskCount`** |
| Mesmo SQL `negative_entries` | polaridade ≤ −0,15 **ou** (polaridade nula e `is_risk_emotion`/emoções negativas) | alimenta `valenceBreakdown.negative` |
| `GET /api/psicologa/paciente/[id]` `summary.riskCount` | `entries.filter(entryHasTextualRisk).length` | **`riskCount`** (semântica **diferente**) |
| `entryHasTextualRisk` | `indicio_textual_risco === "presente"` **e** marcador em `TEXTUAL_RISK_MARKERS` | risco textual confirmado |
| `is_risk_emotion` | flag taxinômica (`tristeza`/`medo`/`raiva`) | **não** é risco clínico |
| `DiaryEntryCard` | mostra acolhimento se `is_risk_emotion` | emoção ≠ alerta textual |
| DrillDown banners | só `entryHasTextualRisk` / incerteza | correto |
| Demo `getDemoPatientSummaries` | `riskCount` a partir de `spec.risk` (indício demo) | terceira semântica |
| `protectedWheelData` | `is_risk_emotion := indicio === "presente"` | reutiliza o campo com semântica textual |

**Conclusão:** o mesmo identificador `riskCount` mistura, em camadas distintas:
1. categorias emocionais “de cuidado” (`is_risk_emotion`);
2. indícios textuais confirmados;
3. (indiretamente) polaridade negativa na lista via `valenceBreakdown`.

API de lista (`/api/psicologa/pacientes`) **propaga** o `riskCount` de `listarPacientesDoPortal` (emoção). O detalhe do paciente usa `summary.riskCount` textual. Consumidores que assumem “alerta clínico” a partir da lista estão semanticamente errados.

---

## 8. Contrato semântico recomendado

| Nome proposto | Significado | Fonte sugerida |
|---|---|---|
| `emotionCareCount` | Relatos cuja categoria emocional é marcada como `is_risk_emotion` (taxonomia) | SQL atual de `risk_entries` |
| `textualRiskCount` | Relatos com indício textual **confirmado** (`entryHasTextualRisk`) | igual `summary.riskCount` atual do detalhe |
| `negativePolarityCount` | Relatos com polaridade ≤ limiar negativo | `valenceBreakdown.negative` / SQL polaridade |
| `textualRiskUncertaintyCount` (opcional) | `indicio === indeterminado` | `entryHasRiskUncertainty` |

**Evitar:** reutilizar `riskCount` sem qualificador.  
**Disclaimer obrigatório em qualquer UI:** ausência de contagem ≠ segurança clínica; contagens são estimativas experimentais, não diagnóstico.

---

## 9. Estratégia retrocompatível

1. **Não** renomear/remover `riskCount` de imediato.
2. Introduzir campos novos **ao lado** (`emotionCareCount`, `textualRiskCount`, `negativePolarityCount`).
3. Por um período: `riskCount` permanece = valor legado daquele endpoint (lista = emoção; detalhe = textual), com comentário de depreciação no código/docs.
4. Atualizar consumidores da lista para `emotionCareCount` ou `textualRiskCount` conforme a intenção real.
5. Só então deprecar `riskCount` (alias → um dos novos, documentado).
6. Sem migração SQLite: são campos derivados na API, não colunas.

Dependências a mapear antes do cutover de nome: `pacientes/route.js`, demos, qualquer cliente que leia `patients[].riskCount`, testes de contrato Node.

---

## 10. Plano de implementação (prioridades separadas)

### P0 — Segurança de interpretação (docs/UI copy, sem mudar cálculos)
- Documentar no `.env.example`/runbook que `riskCount` da lista ≠ risco textual.
- Garantir que nenhum texto de produto chame a lista de “alertas clínicos”.

### P1 — Contrato API aditivo (sem mudar R5)
- Expor `emotionCareCount` / `textualRiskCount` / `negativePolarityCount` em lista e summary.
- Manter `riskCount` legado.
- Testes de contrato Node.

### P2 — Auditoria/revisão experimental da R5 (perfil opt-in, espelhando R1/R3/R4)
- Word-boundary para `prova`/`teste`/`exame`/…
- Negação e citação alheia.
- Exigir coocorrência afetiva **ou** restringir gatilhos administrativos isolados.
- Avaliar em bateria congelada (esta) + regressão freeze; **não** retreinar TF-IDF.
- Só então considerar `EMOTION_R5_REVISION` / inclusão em perfil futuro — **fora** do `revised_r134` atual até evidência.

### P3 — Cutover de nomes / limpeza
- Migrar UI da lista para nomes novos.
- Deprecar `riskCount` com alias.

### Explicitamente fora de escopo agora
- Treino de modelos, thresholds, alteração imediata de R5, cutover Emotion-v2, dados reais.

---

## Segurança (garantias deste relatório)

- Emoção negativa ≠ risco clínico.
- Polaridade negativa ≠ risco clínico.
- Ausência de alerta ≠ segurança clínica.
- Marcadores textuais não foram inventados; R5 não altera `_PT_RISK`.
- Indicadores descritos como estimativas experimentais.

## Recomendação

1. Tratar FPs de Medo do piloto como **defeito conhecido da R5 original por substring**, não como falha do perfil `revised_r134`.
2. Planejar revisão R5 em trilho experimental separado (P2).
3. Corrigir semântica de `riskCount` primeiro via **campos aditivos** (P1), sem confundir o piloto já aprovado operacionalmente.
