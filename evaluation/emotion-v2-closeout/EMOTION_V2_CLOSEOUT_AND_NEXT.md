# Emotion-v2 — Encerramento experimental e próxima fase do produto

**Data:** 2026-12-15  
**Worktree:** `mlops-apresentacao`  
**Decisão:** encerrar ciclo de treino/holdout/heurísticas; manter Emotion-v2 como componente experimental funcional; **sem cutover**.

---

## 1. Resumo final Emotion-v2

### Componentes concluídos

| Componente | Estado |
|---|---|
| Theme-v2-balanced | Artefato experimental estável |
| Emotion TF-IDF (`baseline_tfidf`) | Artefato experimental estável |
| Proveniência emocional `schema_version=1` | Persistida + UI mínima no DrillDown |
| Perfil `revised_r134` (R1/R3/R4) | Opt-in; independente do perfil de modelo |
| R5 revised | Opt-in via `EMOTION_R5_REVISION`; **não** entra no `revised_r134` |
| Contrato aditivo API | `emotionCareCount` / `textualRiskCount` / `negativePolarityCount` (+ `riskCount` legado) |
| Piloto fictício 40 + auditorias R5 + eval independente 60 | Documentados em `evaluation/` |

### Configuração experimental de referência

```text
THEME_MODEL_PROFILE=v2_balanced
EMOTION_MODEL_PROFILE=baseline_tfidf
EMOTION_HEURISTIC_PROFILE=revised_r134
# R5 permanece original por padrão
# EMOTION_R5_REVISION=revised   # apenas opt-in explícito
```

R2 / R6 / R7: originais. Padrão da aplicação (sem essas variáveis): comportamento legado preservado.

### Resultados relevantes (já executados — não reavaliar)

- Piloto `revised_r134`: operacionalmente aprovado; FPs de Medo ligados à **R5 original** (substring).
- R5 revised (dev 24): FP 11→0, FN 0→0.
- R5 revised (independente 60): FP 29→0; finais OK 39→50; recall de disparo 0,92→0,72 (FNs por negação de janela / implícito / léxico).

### Limitações conhecidas (não bloqueantes para produto)

- R5 revised: FNs por janela de `nao`, medo implícito sem afeto lexical, “banca” fora do gated set.
- `riskCount` legado: semânticas distintas lista vs detalhe (campos aditivos existem; UI ainda não os destaca).
- R5 original em substring (`comprovantes`/`testei`) permanece se a flag revised não estiver ativa.
- Não é validação clínica; relatos de eval são fictícios.

### Pendências não bloqueantes

- E2E da R5 revised na 3011 (comando documentado; não executado no encerramento).
- Exibir contagens aditivas na UI profissional.
- Pontes Roda → Copiloto com pergunta contextual (ver §5).
- Não promover R5 nem Emotion-v2 a padrão.

### Rollback

| Camada | Ação |
|---|---|
| Heurísticas R1/R3/R4 | `unset EMOTION_HEURISTIC_PROFILE` |
| R5 revised | `unset EMOTION_R5_REVISION` |
| Modelos | `unset EMOTION_MODEL_PROFILE` / `THEME_MODEL_PROFILE` |
| Trial 3011 | parar só essa instância; SQLite trial isolado |

Sem migração destrutiva de diários; proveniência e campos aditivos são compatíveis com leitores antigos.

---

## 2. Mapa do fluxo atual do produto

```text
[Paciente]
  Diário (texto/áudio)
    → POST /api/diario
      → EmotionDiaryPredictor (TF-IDF + R1–R7)
      → persist emotion (+ emotion_provenance_json)
      → dashboard_cli analyze-batch (tema + polaridade + agent1)
      → salvarAnaliseEntrada (theme_*, polarity, agent1_json)
        ↓
[SQLite trial/prod] diary_entries
        ↓
[Profissional]
  GET /api/psicologa/pacientes     → lista (+ contagens aditivas)
  GET /api/psicologa/paciente/[id] → entries + wheel + longitudinal + summary
        ↓
  Roda ImpactBench (sunburst) ← build-wheel (CLI)
        ↓
  DrillDownPanel (macro/subtema/ocorrência, polaridade, indício textual, proveniência)
        ↓
  Copiloto RAG  POST /api/psicologa/rag  (diários + relatórios + selectedEvidence)
        ↓
  Resposta + cards de evidência (origem por chunk/quote)
```

### Já implementado e funcionando

- Pipeline diário → emoção → tema/polaridade/agent1 → persistência.
- Painel: pacientes, detalhe, filtros de período/valência.
- Roda + drill-down + anotações de subtema + longitudinal resumido.
- Indício textual / polaridade no DrillDown; proveniência heurística quando presente.
- Copiloto extractive/ollama com evidências; `promptSeed` / `showEvidence` já existem.
- Demo sintético ImpactBench; trial isolável (3011 + SQLite trial).

### Parcialmente integrado

- Contagens aditivas na **API**, pouco/nenhum uso na **UI**.
- DrillDown → Copiloto: “Mostrar trecho” preenche evidência; **não** monta pergunta clínica contextual (tema+emoção+período) nem dispara consulta.
- Longitudinal: resumo na UI; pouco amarrado a perguntas RAG.
- `pending` de diários sem subtemas: sinalizado, sem fluxo guiado de reprocesso na UI experimental.

### Ainda falta conectar (lacunas de integração)

1. **Leitura unificada** tema ↔ emoção ↔ polaridade ↔ tempo na mesma superfície (hoje fragmentado entre roda, drill-down e copiloto).
2. **Atalho profissional** “perguntar sobre este subtema/emoção neste período” com origem explícita.
3. Superfície clara para **indício textual confirmado vs cuidado emocional vs polaridade** (evitar ambiguidade do `riskCount` legado).
4. Histórico temporal navegável além do resumo longitudinal (timeline leve).

### Dados duplicados / pouco aproveitados

- `agent1_json` espelha parte de `theme_*` / polaridade (leitura defensiva dupla — OK, mas UI quase só usa um caminho).
- `is_risk_emotion` vs `indicio_textual_risco` vs polaridade: já separados na API; profissional ainda não vê a distinção.
- Proveniência emocional: gravada; uso visual mínimo.
- Evidências do Agent1 / spans: usadas no drill-down; Copiloto nem sempre recebe o contexto semântico (só o span).

---

## 3. Próxima funcionalidade recomendada

### Nome

**Pergunta contextual Roda → Copiloto** (seed a partir do DrillDown).

### Por quê (maior utilidade agora)

O profissional já produz tema, emoção, polaridade, span e proveniência, mas o Copiloto exige reformular a pergunta. Existe gancho `promptSeed` em `CopilotPrompt.jsx` e evidência via `onShowEvidence` — falta o botão/fluxo que **une** esses dados numa pergunta com origem.

### Escopo pequeno e completo (experimental)

1. No `DrillDownPanel`, botão: “Perguntar ao copiloto sobre este trecho”.
2. Montar `promptSeed`:
   - pergunta template com macro, subtema, emoção, polaridade, período;
   - `selectedEvidence` com `record_id` / `entry_id` / `representation_id` / quote / offsets (já usados hoje).
3. Focar o painel do Copiloto (expandir) e opcionalmente auto-submeter em modo extractive **ou** só pré-preencher (preferir pré-preencher + 1 clique Confirmar — mais seguro).
4. Garantir que a resposta continue listando cards de evidência com origem.
5. Teste node/UI mínimo (seed → estado do Copiloto) + smoke manual na 3011 **quando** for a hora (não nesta etapa de encerramento).

### Fora de escopo desta entrega

- Retreino, mudança R1–R7, cutover, timeline completa, redesign da roda, reprocessar históricos.

### Arquivos envolvidos

| Arquivo | Papel |
|---|---|
| `ui/.../DrillDownPanel.jsx` | Botão + payload semântico |
| `ui/.../PsychologistWorkspace.jsx` | Encaminhar seed |
| `ui/.../PatientManagement.tsx` | Estado `promptSeed` → `CopilotPrompt` |
| `ui/.../CopilotPrompt.jsx` | Consumir seed (já parcialmente pronto) |
| `ui/.../api/psicologa/rag/route.js` | Sem mudança se o contrato `selectedEvidence` bastar |
| Teste novo leve em `ui/.../tests/` ou junto aos testes de domínio |

### Plano objetivo de implementação (próxima sessão)

1. Definir shape de `promptSeed`: `{ id, question, evidence }`.
2. Helper puro `buildCopilotSeedFromOccurrence(occurrence, { days, macro, subtema })`.
3. Wire DrillDown → Workspace → PatientManagement → CopilotPrompt.
4. Copy da pergunta: linguagem clínica cautelosa (“com base neste trecho…”), sem diagnóstico.
5. Teste unitário do helper + verificação manual trial (3011) com paciente fictício.
6. Critério de aceite: a partir de um subtema selecionado, o profissional obtém resposta do Copiloto citando a evidência de origem **sem digitar** a pergunta do zero.

### Alternativa (se preferir ainda menor)

Exibir no cabeçalho do Insight as três contagens aditivas do `summary` com rótulos (“cuidados emocionais” / “indícios textuais confirmados” / “polaridade negativa”) — útil, mas **menos** alinhada à ponte relatos↔RAG pedida acima.

---

## 4. O que não fazer agora

- Novas rodadas de treino, holdout ou revisão heurística.
- Cutover Emotion-v2 / R5 revised para padrão.
- Interromper servidores existentes ou alterar app principal automaticamente.
- Commits / push / atualização de branch nesta etapa.
