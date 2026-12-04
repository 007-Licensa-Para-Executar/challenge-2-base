# Contrato de integração dos agentes

Uma paciente fictícia envia “Hoje cuidei dos meus avós”. A API guarda o original no cofre e devolve a representação tratada. A rede pode associar o relato a Vínculos e o Agente 1 pode devolver um subtema com a citação “cuidei dos meus avós”. O orquestrador grava a análise com o ID da entrada, do diário e da representação. A roda mostra a ocorrência em Relacionamentos e Família. Ao perguntar pelo trecho dessa ocorrência, o Agente 2 devolve a mesma citação, os mesmos identificadores e a posição no texto tratado.

## Respostas para a integração

1. **Contrato de entrada.** O adaptador combina `DiaryRecord` protegido com `Agent1Output`. O diário fornece `record_id`, UUID do paciente, `recorded_at`, `treated_text`, `representation_id`, versão do detector e classificação. A análise fornece `entry_id`, `created_at`, rótulo, confiança, subtemas e suas evidências. O envelope `StoredAnalysis` registra o vínculo, a versão e a origem. O armazenamento verifica o conjunto na gravação e na leitura.
2. **Implementação do Agente 2.** O fluxo usa `CopilotService` para perguntas sobre diários e `search_literature` para publicações. Síntese longitudinal completa, rascunho de evolução e briefing metodológico são requisitos de evolução.
3. **Texto e privacidade.** A roda e as contagens usam dados estruturados. Uma pergunta sobre um caso passa pela API de privacidade. O gerador recebe a pergunta tratada e as evidências recuperadas. A ferramenta de literatura recebe a pergunta tratada sem histórico ou contexto dos diários. O original fica no cofre da API de privacidade.
4. **Campos usados.** A roda usa macrotema, subtema e trecho literal. Sentimento, polaridade e indício textual permanecem no artefato. O contrato atual ainda não inclui ABC. A interface agrupa o rótulo da rede em seis macrotemas e preserva sua origem no armazenamento.
5. **Identificadores e datas.** `record_id` é o diário, `representation_id` é a versão tratada e `entry_id` é a execução do Agente 1. A janela usa `recorded_at` em UTC. `created_at` pertence à execução. Reprocessar insere uma revisão e mantém a data do diário.
6. **Ausências e erros.** Uma janela vazia ou busca sem fonte suficiente resulta em `insufficient_evidence`. Um diário tratado sem análise pode sustentar uma busca textual e fica fora dos subtemas. A roda informa a quantidade pendente no campo `pending`. Uma inconsistência validada na leitura interrompe a operação.
7. **Proveniência.** O servidor devolve ID do trecho, do diário, da representação, citação literal e intervalo `[start_char, end_char)` em caracteres Unicode Python. A consulta de subtema também devolve `entry_id`. A validação compara a fatia diretamente com o texto tratado. A literatura devolve trecho, documento, autores, ano e DOI ou URL.
8. **Versões aceitas.** A base integrada aceita `DiaryRecord` protegido `2.0.0`, `StoredAnalysis` `1.0.0` e dados fictícios. Para importar uma fixture legada, use o comando protegido `seed` ou registre os relatos fictícios novamente. O banco legado permanece separado.
9. **Divisão do trabalho.** A #74 cobre contrato, adaptador e persistência do artefato com leitura testável. A #30 cobre a orquestração, ferramentas e consumo por painel e shell.
10. **Testes conjuntos.** O caso de integração verifica a mesma evidência na roda e no chat, Unicode, troca de paciente, representação divergente e revisão sem duplicar o diário. Rodar também os testes do copilot, privacidade, shell e literatura. Na demonstração, trocar de paciente durante uma requisição e conferir que o resultado anterior desaparece.

## Procedimento do Agente 1

O orquestrador trata o texto via HTTP local, classifica com os artefatos sintéticos de `dist/rag-demo`, chama `Agent1Service` e compara cada citação com a representação tratada. Salva a análise por execução e lê a mais recente na roda. Falhas de classificação ou extração deixam o texto tratado disponível. O catálogo de ações do Agente 2 fica no código de `integration_cli.py`. As ferramentas recebem argumentos fixos, usam escopo de paciente e período, e passam pelo armazenamento parametrizado. Solicitações de reprocessamento mostram o ID do diário e aguardam a confirmação na interface.

## Demonstração local

1. Instale Python e Node conforme o README. Na raiz execute `uv sync --locked --extra privacy --extra rag` e siga o [guia da API local](api-local-pseudonimizacao.md) para instalar o modelo português, iniciar o serviço e executar `register-demo`.
2. Execute `uv run --no-sync python -m app.research_demo train`. A primeira execução baixa o encoder E5 usado pela rede temática. A inferência usa apenas o cache local. Gere os pesos e o vetorizador juntos neste checkout, em `dist/rag-demo/`. Os dois artefatos anteriores de nove classes pertencem à versão legada. Inicie o Ollama na máquina com `qwen3:4b` para extração e síntese e `qwen3:0.6b` para o roteamento. Os comandos explícitos do chat continuam disponíveis com o roteador desligado.
3. Inicialize o corpus de demonstração com `uv run --no-sync python -c 'from agents.copilot.literature import LiteratureStore, load_catalog; print(load_catalog(LiteratureStore("data/privacy/literature.sqlite3")))' `. Esse catálogo tem textos sintéticos identificados. Para usar os artigos aprovados, reconstrua o banco seguindo [as instruções de licença e ingestão](rag-literatura-cientifica.md) e use o destino `data/privacy/literature.sqlite3`.
4. Para voz, instale previamente o modelo Whisper local em `data/models/faster-whisper-base` ou no cache do Faster Whisper. A preparação pode ser feita com `uv run --no-sync python -c "from faster_whisper.utils import download_model; download_model('base', output_dir='data/models/faster-whisper-base')"`. O modo integrado consulta arquivos locais. A gravação passa por um temporário de transcrição descartado ao final.
5. Na primeira execução, gere o classificador emocional do diário a partir do dataset GoEmotions PT-BR: na raiz execute `uv run python -m data.fetch_goemotions` e `uv run python -m models.train_emotion`. O artefato fica em `dist/emotion_classifier.joblib` e não é versionado. Em `ui/diario_paciente_next`, execute `npm ci` e `DIARY_INTEGRATION_DEMO=1 npm run dev -- --hostname 127.0.0.1`. Se o Next responder `Could not find the Next.js package (next/package.json)`, as dependências locais estão incompletas: rode `npm ci` nesse diretório e reinicie o servidor. Use `http://127.0.0.1:3000` e cadastre as contas fictícias `ana@integration.test` e `bruno@integration.test` com senhas locais distintas. A carteira do perfil demo contém exclusivamente essas duas contas.
6. Salve um diário de texto e um de voz. Abra `/psicologa` no mesmo endereço e selecione a pessoa no painel. Abra um subtema e consulte o trecho. O mesmo prompt fica no rodapé de Gestão, Roda, Linha do Tempo e Copiloto. Ele usa o paciente e o período selecionados. Na roda, **Mostrar trecho selecionado** envia a citação ao rodapé. Use **Trechos citados** ou **Ollama · Qwen** no rodapé para escolher como o copiloto responde a consultas sobre diários. A aba Copiloto exibe a resposta e as referências na área principal. Digite apenas `/` para abrir o catálogo ou tente `/diarios avós`, `/temas`, `/literatura IA em psicoterapia` ou `/reprocessar ID_DO_DIÁRIO`. Para linguagem natural, escreva a pergunta sem barra. Pelo terminal, `uv run --no-sync bem-estar --privacy` → `/rag` → `chat` abre a mesma base protegida.

O código de busca e as avaliações de literatura vêm da branch do PR #76. O treinamento e o mapeamento da apresentação usam a rede já incorporada à main. A interface integrada é uma demonstração loopback com carteira fixa. Seu teste com dados reais está fora do escopo.

## Verificação da consolidação

- Em checkout isolado no macOS, o diário de Ana por texto e o de Bruno por voz passaram pela API local. Após recarregar o histórico, os dois registros ainda apareciam com a modalidade correta. O e-mail fictício retornou como `[EMAIL]`. O áudio de Bruno foi transcrito com Whisper Tiny.
- Roda e Copiloto devolveram o mesmo trecho, diário, representação tratada, execução do Agente 1 e offsets. Uma consulta do outro paciente foi recusada por falta de evidência. O shell protegido recuperou a mesma fonte no resumo. O Qwen3 4B respondeu ao resumo de Ana com uma citação.
- A aba **Literatura científica** retornou um trecho do índice de demonstração e indicou evidência insuficiente para uma pergunta fora do corpus. O atalho **Síntese com Qwen** e o autocomplete com Tab foram conferidos no navegador.
- O treino CPU da rede de seis temas concluiu com macro-F1 de 0,560 em 45 exemplos sintéticos no teste com limiar. Os dois novos relatos da demonstração receberam **Outros**. A rodada mede o protótipo e usa rótulos experimentais.

## Verificação da demonstração anterior à consolidação

- O smoke HTTP local passou com Next.js, API de pseudonimização real e dois pacientes sintéticos. Verificou gravação, recuperação do trecho, remoção de um identificador, isolamento entre pacientes e abstenção em literatura.
- A suíte Python local passou com 496 testes e 7 pulados. Também passaram o build Python, o build Next.js e os 5 testes Node. O teste da roda e do chat usa uma extração controlada para verificar identidade, revisão e offsets.
- O endpoint do diário transcreveu uma fala sintética em português com Whisper Tiny. O Qwen3 4B extraiu subtemas, e roda e chat devolveram a mesma citação do áudio e o mesmo ID de análise. O Qwen3 0.6B selecionou a operação de contagem a partir de uma pergunta em português. Uma tentativa anterior de extração atingiu o tempo limite e deixou o diário disponível para busca textual e reprocessamento.
- O treino anterior à rede de seis temas gerou os artefatos a partir do corpus sintético atual. O macro-F1 de teste com a política de abstenção foi 0,111 em 43 exemplos. A métrica registra a rodada do demonstrador e limita o que podemos inferir sobre a qualidade da rede.

### Controles para a demonstração

Com Ana ou Bruno selecionado, use **Explorar Roda** para editar o nome exibido e anotar um subtema. A edição preserva o nome da análise original e suas evidências. Em **Linha do Tempo & Relatórios**, selecione 7, 14 ou 30 dias para comparar com a janela imediatamente anterior. Para testar relatórios, use um PDF, DOC, DOCX ou TXT fictício. O painel registra somente nome, tamanho e tipo do arquivo.

No prompt, `/ajuda` lista as opções, `/status` verifica os serviços locais, `/modelos` informa o modelo de resposta, `/historico` abre a linha do tempo e `/limpar` fecha o resultado atual.

Digite `/` para abrir a lista de ferramentas. Por exemplo, digite `/dia` e pressione **Tab** para completar `/diarios`, depois escreva o assunto e envie. Na Roda, use o botão de recolher a resposta para liberar espaço. Você pode reabri-la com as mesmas citações.

### Roteiro de apresentação

[Frases e comandos para copiar no Copiloto](roteiro-teste-copiloto.txt).

Antes de apresentar, carregue o acervo fictício que já vem com o projeto no mesmo banco que o painel usa. Execute na raiz, com a API de privacidade no ar e os artefatos do treino já gerados.

```bash
uv run --no-sync python -m agents.copilot seed --privacy --synthetic --classify --model-path dist/rag-demo/best_theme_mlp.pt --vectorizer-path dist/rag-demo/theme_embedder.joblib
```

O comando pode ser repetido. Ele carrega e classifica os diários que ainda faltam. O contador de análises pendentes informa quantos deles ainda precisam passar pelo Agente 1 para aparecer com subtemas na roda. Escolha **Todo o histórico** para incluir as datas das fixtures.

1. Selecione Ana, digite `/` e execute `/status`.
2. Em **Trechos citados**, execute `/diarios avós` e mostre as fontes.
3. Peça “Conte os temas registrados neste período.” ou execute `/temas` e mostre a contagem.
4. Na roda, abra um subtema e uma ocorrência e clique em **Mostrar trecho selecionado**.
5. Selecione Bruno e repita `/diarios avós` para mostrar que a busca usa o caso ativo.
6. Se houver tempo, execute `/literatura agentes conversacionais bem-estar` e identifique a fonte de demonstração. A síntese com **Ollama · Qwen** pode ser feita repetindo a pergunta do passo 2.

Para preencher as análises pendentes de Ana, com o Ollama local em execução:

```bash
printf '%s' '{"patient":"patient_ana"}' | uv run --no-sync python -m agents.copilot.integration_cli analyze-pending
```

Repita com `patient_bruno` para o outro caso. O comando processa em série e pula os diários já analisados. Depois, abra **Copiloto**, selecione **Síntese com Qwen** e pergunte “Quais são as principais queixas de Ana?” com Ana selecionada. O atalho é `/resumo`. A síntese tem citações e informa quantos diários do período têm análise.
