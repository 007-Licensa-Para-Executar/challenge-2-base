# R5 revised — comparação de desenvolvimento (bateria 24)

**Escopo:** implementação + avaliação de desenvolvimento.  
**Sem** cutover, sem ativar na 3011, sem avaliação independente nesta etapa.

Artefatos: `FREEZE.json`, `r5_dev_compare_metrics.json`, `r5_new_regression_cases_v1.json`, `run_dev_compare.py`.  
Auditoria anterior preservada em `evaluation/emotion-v2-r5-audit/` (package `2f1c8910…`).

## Configuração A/B (constante)

| Item | Valor |
|---|---|
| TF-IDF | `baseline_tfidf` (`65fa1f43…`) |
| Theme | theme-v2-balanced (não usado na inferência R5; hash `7c4d48f7…`) |
| Perfil heurístico | `revised_r134` (R1/R3/R4 revised) |
| R2 / R6 / R7 | originais |
| Polaridade | inalterada |
| Diferença A↔B | somente `EMOTION_R5_REVISION` (`original` vs `revised`) |

## Métricas (rótulo `r5_should_fire`)

| | Original (A) | Revised (B) |
|---|---|---|
| TP / FP / FN / TN | 9 / **11** / 0 / 4 | 9 / **0** / 0 / 15 |
| Precision | 0,45 | **1,00** |
| Recall | 1,00 | **1,00** |
| Finais aceitáveis | 16/24 | 23/24 |

FN novos: **nenhum**.  
R5D12 permanece `surpresa` da rede (aceitável na auditoria incluía `neutro`/`medo`; não é regressão de R5).

## FPs corrigidos (11)

`R5D05`, `R5D06`, `R5D08`, `R5D09`, `R5D10`, `R5D11`, `R5D12`, `R5D14`, `R5D15`, `R5D18`, `R5D22`

Inclui substrings tipo N03/N06 (`comprovantes`/`testei`), prazo/exame/diagnóstico administrativos, negação e citação.

## Medo preservado (9)

`R5D01`–`R5D04`, `R5D07`, `R5D13`, `R5D16`, `R5D17`, `R5D23`

## Interceptações por regras anteriores (B)

`R5D19`→R1, `R5D20`→R3, `R5D21`→R4 (ordem preservada).

## Novos casos de regressão (12)

`r5_new_regression_cases_v1.json`: **12/12** alinhados ao critério `r5_should_fire_revised` com R5 revised + `revised_r134`.

## Recomendação

A revisão **passa** os critérios de desenvolvimento (↓FP, FN estável, medo inequívoco preservado).  
Próximo passo autorizado só depois: **avaliação independente** (não nesta etapa) antes de qualquer promoção a padrão ou inclusão em perfil conjunto.
