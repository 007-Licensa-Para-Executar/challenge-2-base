# Avaliação independente — R5 revised (60 relatos fictícios)

**Escopo:** uma única passagem com rótulos congelados.  
**Sem** alteração de matcher, thresholds, checkpoints, SQLite, 3011 ou cutover.

## 1. Integridade

| Artefato | SHA-256 |
|---|---|
| `models/emotion_predictor.py` (antes=depois) | `9c7c6c7b…c8cb` |
| TF-IDF `emotion_classifier.joblib` | `65fa1f43…100b` |
| theme-v2-balanced `best_theme_mlp.pt` | `7c4d48f7…aeca` |
| theme embedder | `bd917b15…c8fad` |
| **casos 60 (FROZEN)** | `ea06d584…41a1f` |

Confirmações:
- R5 default = `original`; `revised` disponível via `EMOTION_R5_REVISION`.
- `revised_r134` **não** inclui R5 (`r5_revision=original` no probe).
- R2/R6/R7 originais; R1/R3/R4 revised pelo perfil.
- Relatórios de desenvolvimento e auditoria preservados (`evaluation/emotion-v2-r5-revision/`, `…-r5-audit/`).
- Sem sobreposição textual com corpora de avaliação anteriores (assert no runner).

## 2. Composição (60)

| Bloco | n (aprox.) |
|---|---|
| Medo/prova, ansiedade profissional, entrevista, prazo+medo, exame+medo, cirurgia | 25 com `r5_should_fire=true` |
| Prazo admin, comprovantes, testes software, exame rotina, negação, citação, concluídos, ambíguos, controles | 35 com `false` |
| Comprimento | curto 43 / médio 13 / longo 4 |
| Ambíguos | 18 |

Arquivo: `r5_independent_cases_v1.json`.

## 3. Configuração A/B (constante)

`baseline_tfidf` + `EMOTION_HEURISTIC_PROFILE=revised_r134` + polaridade igual.  
Única diferença: `EMOTION_R5_REVISION=original` vs `revised`.  
Processo Python isolado (sem flags da 3011).

## 4. Métricas de disparo R5 (separadas da emoção final)

| | Original (A) | Revised (B) |
|---|---|---|
| TP / FP / FN / TN | 23 / **29** / 2 / 6 | 18 / **0** / **7** / 35 |
| Precision | 0,44 | **1,00** |
| Recall | 0,92 | **0,72** |
| Disparos R5 | 52 | 18 |

### Emoção final aceitável (critério operacional distinto)

| | A | B |
|---|---|---|
| Finais OK | 39/60 (65%) | **50/60 (83%)** |
| Δ | — | **+11** |

Por comprimento (disparo R5, revised): curto recall 0,67; médio 1,00; longo 0,67. FP=0 em todos.

## 5. Casos corrigidos (FP original → TN revised)

29 IDs: prazos admin, comprovantes, testes técnicos, exames de rotina, negações, citações, prova/entrevista concluídas ou ambíguas, controles positivos com “prazo/exame” lexical — ver `delta.fp_fixed_ids` em `r5_independent_metrics.json`.

Negação/citação (6/6) corretamente sem R5 em B: R5I41–46.

## 6. Regressões de disparo (FN novos) — **sem correção nesta etapa**

| ID | Texto (resumo) | Final B | Observação |
|---|---|---|---|
| R5I12 | “Não consigo dormir… entrevista” | **neutro** (ruim) | `nao` na janela de 48 chars **nega** `entrevista` (falso negativo de negação) |
| R5I13 | “medo de **não** cumprir o **prazo**…” | medo (rede OK) | idem: `nao cumprir` nega `prazo` |
| R5I37–40 | medo implícito (prova/concurso + somatização) | neutro/raiva | substantivo avaliativo **sem** afeto lexical forte aceito pelo gate |
| R5I08 | “nervosa” + **banca** (não é gatilho) | medo (rede OK) | FN também no original; “banca” fora do léxico gated |

FN herdados/compartilhados: R5I08. Original também FN em R5I06; revised **corrige** R5I06 (`avaliacao`+medo).

**Medo explícito preservado (17):** ambos disparam em R5I01–05,07,09–11,14–16,33–36,60.

**Medo implícito identificado pela R5 revised:** 0/4 (R5I37–40).

## 7. Quando a R5 revised não dispara

Contagem nos 42 relatos sem R5 em B:
- **raw_network:** 41 (previsão bruta prevalece)
- **R2_positive_polarity_veto:** 1
- R6/R7: **0** nestes 60

Não atribuir ao TF-IDF o que veio de `rule_id` heurístico.

## 8. Confiança / erros finais

- Boost de confiança por R5 revised: casos em `heuristic_confidence_boost_revised_r5`.
- Erro final com conf ≥0,85 em B: **R5I46** (citação → rede `medo`; R5 corretamente silente; final operacional falhou o aceitável `neutro`).

## 9. Testes automatizados

- Pytest (env limpo): R5/R1/R3/R4, perfil, proveniência, artefatos, polaridade — **121 passed**.
- Node: heuristics, proveniência, riskCount, domain-boundaries, wheel-indicators — **41 passed**.
- SQLite/API contracts: ver log da sessão (tmp DB).

## 10. E2E futuro (NÃO executar agora)

Não reiniciar 3011. Comando sugerido (shell **separado**):

```bash
cd ui/diario_paciente_next
THEME_MODEL_PROFILE=v2_balanced \
EMOTION_MODEL_PROFILE=baseline_tfidf \
EMOTION_HEURISTIC_PROFILE=revised_r134 \
EMOTION_R5_REVISION=revised \
ENABLE_OLLAMA_EMOTION=false \
NEXT_DIST_DIR=.next-emotion-v2-trial \
AUTH_DATABASE_PATH=data/auth-emotion-v2-trial.sqlite \
PORT=3011 HOSTNAME=127.0.0.1 \
npm run dev -- --hostname 127.0.0.1 --port 3011
```

Rollback: `unset EMOTION_R5_REVISION` (R5 volta ao original).

## 11. Veredito

A R5 revised **generaliza bem contra FPs administrativos/técnicos** em textos inéditos (29→0) e **melhora a emoção final aceitável** (+11).  
Porém o recall de disparo cai (**0,92→0,72**) por: (1) janela de negação excessivamente ampla; (2) medo implícito sem afeto lexical; (3) léxico gated incompleto (“banca”).

**Promissora para reduzir Medo falso, ainda não pronta para promoção a padrão** sem revisão pontual desses FNs (fora desta avaliação).  
Próximo passo opcional: E2E na 3011 com a flag, depois decisão de cutover separada.
