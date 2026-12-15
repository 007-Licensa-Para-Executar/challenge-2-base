# Evolução temporal — temas e emoções estimadas

## Contrato de agregação

| Regra | Valor |
| --- | --- |
| Fonte | `entries[]` do endpoint de detalhes do paciente (já filtrado por `days`/valência) |
| Fuso | `America/Sao_Paulo` |
| Semana | Segunda → domingo; chave = data da segunda (`YYYY-MM-DD`) |
| Mês | `YYYY-MM` |
| Emoção | `primary_emotion` (1 por relato); vazio → `sem_classificacao` |
| Macrotema | `theme_macro` ou `agent1.macro_tema_validado`; vazio → `sem_classificacao` |
| Múltiplos | Não há multi-label: 1 relato = +1 emoção +1 macro |
| Baldes vazios | Preenchidos entre o primeiro e o último período com dados |
| Métrica | Contagem absoluta; proporção opcional = count / entryCount do balde |
| Tendência clínica | **Não** inferida; sem BM25 |

## UI

- Seção **Linha do Tempo & Relatórios** → painel *Temas e emoções estimadas no tempo*.
- Clique no balde → lista de relatos → **Abrir no DrillDown** (preserva paciente; troca para Insight).

## Limitações

- Gráficos usam só o recorte já carregado pela API (`days`), não um endpoint temporal dedicado.
- Top 6 séries por frequência global; demais somem na legenda (ainda entram no total do balde via `entryCount`).
- Relatos sem subtema no ImpactBench abrem ocorrência mínima (fallback), não reprocessam.

## Próxima melhoria

- Filtro explícito de intervalo customizado (data início/fim) independente de 7/14/30/all, com endpoint de agregação server-side opcional para históricos longos.
