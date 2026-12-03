# Avaliação e observabilidade

O MLflow guarda o histórico de experimentos locais. Uma rodada reúne parâmetros, métricas e artefatos. O relatório do CI entrega ao time a comparação de cada mudança com a referência. Os dados de avaliação são sintéticos.

## Comparar a rede temática no MLflow

A roda usa os pesos e o vetorizador temático que o dashboard carrega de `dist/`. O treinamento de `models.train` produz esses artefatos e registra o experimento temático no MLflow. O comando `bem-estar-mlops` mantém um pipeline distinto, `mlp-sentiment-classifier`, com registro e promoção próprios.

Execute na raiz, com o ambiente sincronizado. Inicie a interface após a primeira rodada criar o banco:

```bash
mkdir -p dist
MLFLOW_TRACKING_URI=sqlite:///dist/observabilidade-tracking.db uv run python -m models.train --embedder clinical --epochs 1 --cv-folds 2 --batch-size 128 --init-strategy gaussian --seed 42 --dist-dir dist/observabilidade-42
uv run mlflow ui --backend-store-uri sqlite:///dist/observabilidade-tracking.db --host 127.0.0.1 --port 5002
```

Abra o [MLflow local](http://127.0.0.1:5002). Para medir variação, repita com seeds 43 e 44, usando um diretório de saída por rodada. Para comparar duas configurações, use as mesmas seeds nos dois grupos e confira o manifesto dos splits. Para uma comparação final entre modelos, use um holdout fixo que ficou de fora das escolhas de configuração.

Em **Compare**, confira os parâmetros e o macro-F1. Abra a matriz de confusão e os relatórios por classe nos artefatos. Examine quantos exemplos havia em cada classe e quantas previsões foram rejeitadas pelo limiar. Um ganho concentrado em poucos relatos merece inspeção. A queda de desempenho na validação enquanto o erro de treino diminui é um sinal de sobreajuste.

## Ler o relatório

- **Rede.** Compare macro-F1, F1 por classe, suporte e cobertura. Use a matriz de confusão para escolher um erro a investigar.
- **Busca.** Recall@5 indica a fração de fontes esperadas recuperadas entre os cinco primeiros resultados. Uma queda sugere investigar corpus, filtros e ranking.
- **Resposta.** Uma citação válida aponta para a fonte correta. Uma afirmação sustentada também precisa estar apoiada pelo conteúdo dessa fonte. A avaliação real com Qwen deve medir essa diferença e verificar abstenção quando falta contexto.
- **Privacidade.** Separe falsos negativos, quando um identificador escapa, e falsos positivos, quando a máscara remove contexto útil. Compare por tipo e pelo detector utilizado.
- **Operação.** Compare p50 e p95 por etapa no mesmo ambiente e com carga equivalente. Identifique erros, timeouts e pendências de análise. Uma amostra pequena deve vir acompanhada do número de medições.

Ao revisar um PR, registre a mudança observada, um caso sintético que ajude a explicá-la e a decisão. Use as primeiras rodadas para estimar variação antes de fixar limites quantitativos. As invariantes de isolamento e proveniência têm testes de regressão próprios.


## Telemetria local

Para acompanhar o fluxo no navegador, inicie o Next com `COPILOT_TELEMETRY=1`
e `COPILOT_TELEMETRY_PATH` apontando para um arquivo JSONL absoluto em diretório
local ignorado pelo Git. Para o shell, as mesmas variáveis habilitam o arquivo.
Sem o caminho, o shell emite os eventos em stderr. Cada registro contém somente
etapa, tempo em milissegundos e resultado. Consulte a cobertura de análises no
dashboard e trate o tempo de uma requisição completa separadamente do tempo de
suas etapas.

Execute `uv run python -m agents.telemetry CAMINHO.jsonl` para calcular p50,
p95 e contagens por resultado. Etapas sem amostra aparecem com percentis nulos.
O workflow **Offline observability benchmark** publica JSON e Markdown no PR.
A rede temática fica no MLflow local e a geração real permanece uma avaliação
separada. O detector de entidades da suíte offline usa entidades rotuladas,
então essa suíte verifica o procedimento e os reconhecedores determinísticos
de CPF, telefone e e-mail. Ela precisa ser complementada pela avaliação do
detector português instalado localmente.

O CI também publica `thematic-training-evidence` a partir do treino que já
executa para os testes do dashboard. Uma época com o vetorizador clínico é uma
referência de CI. Compare experimentos controlados no MLflow para decidir
qual configuração usar.
