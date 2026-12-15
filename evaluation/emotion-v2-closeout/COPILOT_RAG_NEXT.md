# Copiloto RAG — mapa, contrato e entrega mínima

**Data:** 2026-12-15  
**Escopo:** evolução funcional (sem treino/heurísticas/cutover).

---

## 1. Mapa do Copiloto atual

| Camada | O que existe |
|---|---|
| UI dock | `CopilotPrompt.jsx` — modos *Trechos citados* / *Apoio técnico* |
| Insight → evidência | `showEvidence` no drill-down (submete `/diarios Mostre o trecho…`) |
| Demo protegida | `ProtectedAnalysisPanel` → `promptSeed` + `SelectedEvidence` |
| API diário/relatórios | `POST /api/psicologa/rag` → `dashboard_cli rag-query` (BM25 temporário) |
| API literatura | `POST /api/psicologa/literatura` (demo integrada / bridge científica) |
| Isolamento | Auth psicóloga; filtro por `patientId` + período; modo ollama **não** recebe relatos |

### Já disponível
- Recuperação extractive com cards de citação.
- `insufficient_evidence` quando não há registros.
- Atalhos `/resumo` `/temas` no modo integrado.
- Literatura em fluxo separado (não misturado ao BM25 do diário no portal).

### Lacunas (antes desta entrega)
- Insight não montava pergunta contextual com distinção relato vs estimativa.
- Atalhos de tema/emoção/trabalho ausentes no portal não integrado.
- Títulos de origem do RAG não expunham tema/emoção estimados.
- Cards sem rótulo explícito diário vs relatório vs literatura.

---

## 2. Contrato de evidências (tipos)

| Tipo | Significado | Onde aparece |
|---|---|---|
| `diary_quote` | Texto escrito pelo paciente | `evidence[]` + rótulo “Relato do paciente” |
| `clinical_report` | Relatório pós-consulta indexado | `evidence[]` + “Relatório clínico” |
| `literature` | Documento científico | `sources[]` + “Literatura científica” |
| `theme_estimate` / `emotion_estimate` / `polarity_estimate` | Inferência computacional | Pergunta seed + `source_title` (não como fala do paciente) |
| `insufficient_evidence` | Sem base recuperada | `status` + aviso na UI |

**Regra:** respostas extractive não devem apresentar macrotema/emoção/polaridade como se o paciente as tivesse escrito.

---

## 3. Entrega escolhida (menor valor real)

**Pergunta contextual Insight → Copiloto** + atalhos portal + rótulos de origem.

Por quê: reutiliza `promptSeed`/RAG/BM25; não mexe em modelos; fecha a ponte relatos↔consulta que o profissional mais sente falta. Alternativa “só contagens aditivas” foi descartada por menor ligação ao Copiloto.

### O que foi implementado
1. Helper `copilotContextSeed.js` (seed + atalhos + labels + `source_title`).
2. Botão **Perguntar ao copiloto** no DrillDown → abre seção Copiloto com pergunta pré-preenchida (sem `selectedEvidence` no portal, evitando 400).
3. Atalhos: temas frequentes / evolução emocional / trabalho.
4. RAG portal: `source_title` com estimativas; texto indexado = só relato.
5. Cards com `provenanceTag` por tipo; aviso de evidência insuficiente.

---

## 4. Como testar na instância experimental

Não reiniciar servidores automaticamente. Em shell separado (quando for o caso):

1. Abrir painel profissional na trial (ex.: `:3011`) com paciente **fictício** que tenha diários.
2. Insight → selecionar subtema → ocorrência → **Perguntar ao copiloto**.
3. Conferir pergunta (trecho entre aspas vs “Contexto computacional”).
4. Enviar em *Trechos citados*; ver cards “Relato do paciente” e títulos com “tema/emoção estimada”.
5. Usar atalhos Temas / Evolução / Trabalho.
6. Período sem relatos → `Evidência insuficiente`.
7. Modo *Apoio técnico* não deve consultar diários.

Testes automatizados: `node --test tests/copilot-context-seed.test.mjs`

---

## 5. Validação E2E na :3011 (2026-12-15)

Instância trial isolada: porta **3011**, SQLite trial, `NEXT_DIST_DIR=.next-emotion-v2-trial`, Node 22, Theme-v2-balanced, Emotion TF-IDF, `revised_r134`, R5 original.

| Caso | Resultado |
|---|---|
| A — ocorrência Insight → “Perguntar ao copiloto” | PASS — pergunta seed + autoSubmit; 1 trecho do diário A (`4af3737f…`); rótulo “Relato do paciente”; estimativas só no `source_title` |
| B — atalho “Dificuldades no trabalho” | PASS em A (cita cobrança de metas); em B → evidência insuficiente (sem vazamento) |
| C — Antártida / sem suporte | PASS — `insufficient_evidence`, 0 cards |
| D — troca A ↔ B | PASS — trabalho só em A; família só em B |

Artefato: `copilot_rag_e2e_3011.json`. Correção mínima: race do `autoSubmit` em `CopilotPrompt.jsx` (consumir seed só ao disparar o one-shot).

## 6. Limitações conhecidas
- BM25 **não calcula evolução temporal**; o atalho “Evolução emocional” declara a limitação e não inventa tendência — falta agregação por datas.
- BM25 não “calcula” frequência de temas; atalho de temas depende de termos no texto + título.
- Literatura permanece rota/UI separada; atalho “literatura sobre este tema” ainda não cruza automaticamente.
- `selectedEvidence` pinado continua só no fluxo demo protegida / Clara.
- Extractive resume a resposta como “N trechos encontrados”; o conteúdo útil está nos cards.

## 7. Modo combinado Diário + Literatura (2026-12-15)

Reutiliza `POST /api/psicologa/rag` + `POST /api/psicologa/literatura` em paralelo; merge só no cliente (`copilotCombinedEvidence.js`).

| Modo UI | Comportamento |
|---|---|
| Diário | BM25 diário/relatórios (como antes) |
| Literatura | BM25 científico; sem `patientId` |
| Diário + Literatura | Ambos; grupos **Evidências dos relatos** / **Evidências científicas** |
| Apoio técnico com IA | Inalterado |

Trial `:3011`: `LITERATURE_DB_PATH=…/literature-emotion-v2-trial.sqlite` (catálogo demo sintético). Loopback liberado para `next start` local. Artefato: `copilot_combined_e2e_3011.json`.

## 8. Insight → Literatura por macrotema (2026-12-15)

No DrillDown (anel 1): **Pesquisar literatura sobre este tema** → modo Literatura + pergunta de `MACRO_LITERATURE_PROMPTS` (`buildMacroLiteratureAskSeed`). Auto-envio exceto em **Outros** (refinamento manual). Macrotema = estimativa; nenhum relato entra no índice científico.

## 9. Próximas melhorias de produto
1. Agregação temporal (evolução por datas) além do BM25.
2. Expor contagens aditivas (`textualRiskCount`…) no Insight.
3. Resposta extractive com parágrafo curto que cite IDs sem inventar.
4. Seed combinado opcional (macrotema → Diário + Literatura) com confirmação explícita.
