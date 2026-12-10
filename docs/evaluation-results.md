# Estado da avaliação real - 26/10/2026

> **Snapshot histórico:** este arquivo registra verificações observadas nessa
> data. Não substitui a metodologia em [evaluation-method.md](evaluation-method.md)
> nem representa o estado atual das versões posteriores. Consulte o manifesto e
> os arquivos incrementais locais antes de reutilizar qualquer número.

## Verificações concluídas

- Python 3.12 e dependências fixadas por uv.lock.
- 78 testes automatizados passaram, sem chamadas a modelos reais.
- Ruff check e format check aprovados.
- Wheel construído e instalado em ambiente isolado; os 100 casos são carregados fora do checkout.
- Pacote fonte inspecionado para excluir runtime, credenciais e bancos locais.
- Integração real com Ollama: modelo inexistente retornou erro sanitizado, sem extração, e o
  estado de erro foi persistido no SQLite. Isso testa falha operacional, não classificação.

## Ambiente preparado

- Apple M1, 8 GB RAM, macOS 14.4.1.
- Ollama v0.40.11, pacote Darwin oficial verificado por SHA-256.
- Servidor somente em loopback, OLLAMA_NO_CLOUD=1, um modelo e uma requisição por vez.
- Contexto de 2.048 tokens, temperatura 0, saída limitada a 160 tokens.
- Qwen3 4B Q4_K_M e Gemma 3 4B Q4_K_M como candidatos, sem vencedor declarado.

## Medição semântica

**Ainda não concluída.** Os downloads dos modelos estão em andamento e foram observados
como lentos nesta execução. Ainda não há accuracy, F1, estabilidade, latência de inferência
ou memória de modelo medidas que possam fundamentar uma escolha. Não confundir testes com
SDKs simulados, tempo de download ou erro de modelo ausente com avaliação de qualidade.

Uma execução local em segundo plano foi iniciada para aguardar os dois downloads e rodar
três repetições de desenvolvimento e holdout, sequencialmente. O estado está em
`results/benchmark-state.json`; tentativas em `results/dev.jsonl` e `results/holdout.jsonl`,
e resumos em `results/dev.json` e `results/holdout.json`. O processo depende de o servidor
Ollama e o processo local permanecerem ativos; não é uma automação agendada nem uma promessa
de conclusão após reiniciar o computador. O aguardo dos downloads tem limite de duas horas.

O runner preserva tentativas incrementais e permite retomar com `--resume`.
Os comandos completos e a interpretação das métricas estão em [evaluation-method.md](evaluation-method.md).
Relatórios locais ficam em results/ e não são commitados automaticamente.

Todas as anotações de referência dos 100 exemplos ainda precisam da revisão independente
de duas pessoas do grupo. Mesmo depois do benchmark, os resultados serão preliminares e
não validarão uso clínico, triagem de crises ou atendimento a pacientes.

## Revisão do caso sem fonte com retorno na recuperação (`test_05`)

- **Caso e escopo:** consulta negativa `test_05` (`expected_abstention: true`, `expected_record_ids: []`) no benchmark sintético `patient_demo` (`split: "test"`).
- **Evidência:** o `Retriever` em modo `bm25` (`min_score: 0.0`) avalia sobreposição lexical de tokens e retornou o registro `bruno_10` (menção a `cartão-postal` vs. consulta sobre `cartão bancário`), marcando `abstained: false` na camada de recuperação e reduzindo a taxa de abstenção apenas da busca (`0.75` no conjunto completo de 4 negativas; `0.50` no recorte `test` de 2 negativas). Em separado, a camada de geração/resposta (`CopilotAnswer` / `OllamaGenerator`) exige evidência válida para `status: "ok"` e aciona `insufficient_evidence` quando não há suporte suficiente.
- **Decisão:** manter `test_05` como teste de regressão de falso positivo lexical na recuperação, reportar a taxa de abstenção com seu denominador explícito e avaliar a sustentação da resposta do Qwen em etapa distinta da recuperação.
