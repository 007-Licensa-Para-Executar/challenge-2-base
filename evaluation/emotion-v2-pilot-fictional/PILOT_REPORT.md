# Relatório final — Piloto fictício Emotion-v2 (`revised_r134`)

**Data:** 2026-12-15  
**Pacote:** `pilot_cases_v1.json`  
**Hash do pacote:** `f21a8c21e50d4aa30ef4f38052e924ce19676236ed43eea5a64af38c0de1588d`  
**Paciente trial:** `daec20cf-a510-4d4f-8836-7d74715f9194` (Piloto R134 Ficticio)

> Este relatório separa **aceitação operacional** de **qualidade do modelo**.  
> Métricas de classificação **não** constituem validação clínica.

---

## 1. Configuração e hashes

| Item | Valor |
|---|---|
| Porta / PID | 3011 / next-server (~375245) |
| Node | v22.24.0 |
| `THEME_MODEL_PROFILE` | `v2_balanced` |
| `EMOTION_MODEL_PROFILE` | `baseline_tfidf` |
| `EMOTION_HEURISTIC_PROFILE` | `revised_r134` |
| `ENABLE_OLLAMA_EMOTION` | `false` |
| Offline HF/Transformers | `1` |
| `NEXT_DIST_DIR` | `.next-emotion-v2-trial` |
| `AUTH_DATABASE_PATH` | absoluto → `…/auth-emotion-v2-trial.sqlite` |
| Flags `EMOTION_R{1,3,4}_REVISION` | ausentes |
| TF-IDF | `65fa1f43…` |
| Theme MLP | `7c4d48f7…` |
| Embedder | `bd917b15…` |

Health pós-piloto: `ok`, `workerWarm`, `emotion.selected=baseline-tfidf`, `heuristicProfile=revised_r134`, R1/R3/R4=`revised`.

---

## 2. Manifesto dos 40 casos

Arquivos:
- `evaluation/emotion-v2-pilot-fictional/pilot_cases_v1.json`
- `evaluation/emotion-v2-pilot-fictional/PILOT_MANIFEST.json`
- `evaluation/emotion-v2-pilot-fictional/FROZEN`

Distribuição: 6 neutros, 5 positivos, 5 tristeza/luto, 5 medo, 5 raiva, 5 nojo, 3 surpresa, 3 físicos, 3 ambíguos.  
Rótulos congelados **antes** da inferência; não editados depois.

---

## 3. Quantidade processada

**40/40** relatos fictícios persistidos no trial e lidos pela API profissional.  
0 falhas HTTP de API no lote.

---

## 4. Acurácia e métricas por classe (qualidade — não clínica)

| Métrica | Valor |
|---|---|
| Acurácia em casos claros (`ambiguous=false`) | **91,7%** (22/24) |
| Compatibilidade com referências múltiplas (40) | **90%** (36/40) |
| Recall (clear + único alvo) | alegria/tristeza/medo/raiva/nojo: cobertura OK nos clear singleton; neutro 4/6 |

Erros claros: **N03**, **N06** (neutro → medo via R5).  
Ambíguos fora da lista aceitável: **S02** (→ medo/R5), **S03** (→ neutro).

---

## 5. Casos neutros incorretos

| ID | Predição | Mecanismo |
|---|---|---|
| N03 | medo | R5 (`planilha`/`comprovantes`? / gatilho avaliativo residual) + boost |
| N06 | medo | R5 + boost |

Demais N01/N02/N04/N05 → neutro OK.

---

## 6. Intervenções por regra

| Regra | n | Variante |
|---|---|---|
| R5_assessment_anxiety | 7 | — |
| R3_grief | 4 | `r3_v1_revised` ×4 |
| R4_disgust | 4 | `r4_v1_revised` ×4 |
| R1_hostility | 3 | `r1_v1_revised` ×3 |
| R6_dejection | 2 | — |
| R2_positive_polarity_veto | 1 | — |
| R7 | **0** | — |

FP soft esperados (X02 R3, A04 R4, F* R4, R04 R1): **nenhum**.  
FN soft de regras esperadas em casos claros: **nenhum** (T01–T04 R3; R01–R03 R1; A01–A02 R4).

---

## 7. Comparação rede → final

12 casos com emoção bruta ≠ final (ex.: T01 neutro→tristeza/R3; R02/R03 neutro→raiva/R1; A02/A03 raiva→nojo/R4; P03 neutro→alegria/R2; X03 neutro→tristeza/R6).

---

## 8. Confiança e erros de alta confiança

- Intervenções com `confidence_changed`: **15**
- Erros com confiança final ≥ 0,85: **N03, N06, S02** (todos R5)
- Raw confidence &lt; 0,45: ver `pilot_metrics.json` → `confidence.low_raw_confidence_lt_0_45`

---

## 9. Indicadores de risco (segurança)

| Checagem | Resultado |
|---|---|
| Risco textual confirmado (`presente` + marcador) | **1** — X03 |
| `summary.riskCount` (API paciente) | **1** (= textual, não emoção) |
| Sintomas físicos com alerta textual | **0** |
| Banner DrillDown por só `is_risk_emotion` | **Não** (canal textual separado) |
| `is_risk_emotion=true` sem risco textual | 20 casos (taxonomia tristeza/medo/raiva) — **não** é alerta clínico no detalhe |

**Limitação conhecida (não alterada):** `listarPacientesDoPortal.riskCount` ainda soma `is_risk_emotion` (nomenclatura enganosa na lista). Por isso o piloto **não** está pronto para uso real.

---

## 10. Integridade da persistência

- POST → SQLite trial → API: **0 mismatches** de proveniência/regra/perfil
- `schema_version=1`, `model_source=baseline_tfidf`, `heuristic_profile=revised_r134`, revisões r1/r3/r4=revised em **40/40**
- Banco principal: **tamanho inalterado** (114688); mtime estatístico equivalente (sem abertura RW do principal neste piloto)

---

## 11. Resultado visual do painel

- Roda ImpactBench: **6 macrotemas**, 40 relatos no paciente piloto
- UI mínima implementada em `DrillDownPanel.jsx`: exibe **Perfil heurístico** e **variante** (`r*_v1_revised`) na intervenção
- Rebuild trial + restart 3011 aplicados antes da revisão visual
- Disclaimer experimental preservado; polaridade ≠ risco clínico nos aria-labels

---

## 12. Problemas e limitações

1. Script inicial usou chave `relato` em vez de `entry` — dados estavam corretos no SQLite; métricas reconstruídas sem reenvio.
2. R5 dispara em 2 neutros e 1 surpresa (qualidade do modelo/heurística R5 original — **não ajustada** neste piloto).
3. R7 não apareceu neste pacote (0 usos).
4. `riskCount` da lista de pacientes continua semanticamente confuso.
5. Ausência de alerta textual **≠** segurança clínica.

---

## 13. Critérios de interrupção

**Nenhum critério crítico acionado** (sem fallback silencioso, perfil estável, sem banco principal, sem dados reais, proveniência íntegra, risco textual não gerado só por emoção no DrillDown).

---

## 14. Recomendação de continuidade

### Operacional: **APROVADO** (piloto fictício)
Configuração estável, worker sem fallback, 40/40 processados, proveniência e persistência consistentes, isolamento do trial confirmado, emoção ≠ risco textual no detalhe profissional.

### Qualidade do modelo: **relatar, não “aprovar clinicamente”**
~92% em casos claros; atenção a FP de R5 em neutros; R1/R3/R4 revised comportaram-se conforme o desenho anti-FP neste pacote.

### Próximos passos (fora desta etapa)
- Não cutover / não default.
- Opcional: dívida de renomear `riskCount` da lista.
- Não retreinar nem mudar thresholds com base nestes números.
- Qualquer piloto com dados reais exige novo protocolo ético/legal — **não autorizado aqui**.

Artefatos: `pilot_metrics.json`, `pilot_raw_results.json` (parcial), `PILOT_MANIFEST.json`.
