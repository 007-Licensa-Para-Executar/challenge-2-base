# Staging econômico no Azure

O staging mantém interface, SQLite e serviços de consulta leves no Azure.
Para a síntese com Qwen, o backend chama Ollama em uma máquina da equipe
quando ela está conectada. Use exclusivamente as fixtures documentadas.
A conta do Azure e a conta do GitHub controlam infraestrutura e publicação.
O Ollama continua com os modelos locais do projeto.

## Túnel para o Ollama

Execute o servidor web no host Linux com o runtime Python do guia de deploy.
Mantenha as portas 3000, 8001 e 11435 em loopback. Use acesso do time por
túnel SSH e mantenha apenas o SSH na regra de entrada autorizada.
Se o app estiver em um container, o loopback dele é outro. Este roteiro
usa o processo no host até validar a topologia de rede do container.

Na máquina da equipe, com Ollama servindo apenas no loopback na porta 11434:

```sh
ssh -i ~/.ssh/diario-staging -NT \
  -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
  -R 127.0.0.1:11435:127.0.0.1:11434 usuario@host-staging
```

Mantenha `GatewayPorts no` no servidor SSH. No host, confirme que
`curl -fsS http://127.0.0.1:11435/api/tags` retorna os modelos esperados.
Inicie o app e o processo Python com `COPILOT_OLLAMA_PORT=11435`.
O catálogo integrado usa esse mesmo destino para roteamento, extração,
status e síntese. A configuração aceita somente a porta. O endereço de
destino do app permanece em `127.0.0.1`.

Para acessar o painel:

```sh
ssh -i ~/.ssh/diario-staging -NT -L 13000:127.0.0.1:3000 usuario@host-staging
```

Abra <http://127.0.0.1:13000/psicologa>. Com um paciente de demonstração,
teste uma busca em **Trechos citados** e depois em **Síntese com Qwen**.
Feche o túnel do modelo, repita ambas e confira que o app sinaliza a falha
na síntese e que o modo extrativo continua consultando as fontes. As duas
consultas precisam da API de privacidade local disponível. Cadastros,
arquivos locais e bancos devem sobreviver ao reinício da VM.

## Critério para provisionar

- Confirmar na assinatura a franquia do SKU e a cota da região. Uma
  B2ats v2 tem 1 GiB de RAM. Validar primeiro o consumo do web, do worker
  Python e do detector português sob esse limite. O Dockerfile atual
  inclui PyTorch e embeddings e o healthcheck aquece o worker.
- Calcular o ano inteiro com disco, IPv4 e tráfego. Como referência
  de varejo em North Central US, um SSD Standard E4 LRS custa US$ 2,40/mês,
  e um IPv4 Standard custa US$ 0,005/h. Se a computação for coberta
  integralmente pela franquia, os dois somam cerca de US$ 72,60 em 365 dias,
  além de operações de disco e tráfego. Sem a franquia, somente a VM
  acrescentaria cerca de US$ 82,34 nesse exemplo.
- Verificar o fluxo protegido em build de produção local antes de
  habilitá-lo para o time. O catálogo ainda tem condicionais de modo de
  desenvolvimento e o acesso profissional precisa passar pelos controles
  do ambiente.
- Depois do smoke hospedado, configurar o workflow manual com imagem
  por SHA, ambiente `staging`, healthcheck e rollback do app. A restauração
  do banco deve ser testada separadamente.

A franquia estudantil tem prazo. Planeje a renovação ou migração antes
do vencimento para manter o endereço disponível para além do primeiro ano.

## Atualizar pelo GitHub

Abra **Actions → Deploy Azure staging → Run workflow** e escolha `main` e a ação desejada (`plan`, `smoke` ou `deploy`).
`build` prepara a imagem (e, com `run_tests` ligado ou em `deploy`, executa os testes Python, smoke tests de terminal e testes de contrato do frontend).
Com `action=deploy`, o job `deploy` (após `build`) publica a imagem por SHA no GHCR e atualiza a VM via `deploy/azure-staging-deploy.sh`.
Com `action=smoke`, o job `smoke` consulta o serviço já implantado via `deploy/azure-staging-smoke.sh`, sem rebuild.
O ambiente `staging` usa OIDC e tem a branch `main` autorizada.
O container publica o painel apenas no loopback da VM. O grupo de
segurança e o túnel SSH são a fronteira de acesso ao staging. O volume
`diario_staging_sqlite` mantém o banco do portal entre atualizações.

O deploy verifica `/api/health` e `/psicologa` e tenta restaurar o
container anterior se a troca falhar. O rollback de container preserva
o volume. Migrações de banco exigem backup e teste de restauração.
O fluxo protegido completo, com sua API de privacidade e cofre próprios,
segue o roteiro de validação acima.

## Orçamento do piloto

O orçamento mensal de US$ 5 para `rg-diario-staging` envia avisos em
US$ 3 e US$ 5. Em US$ 5 de custo contabilizado, um grupo de ações
dispara uma Logic App que só pode desalocar `vm-diario-staging`.
O deploy do GitHub pressupõe que a VM esteja ligada e não tem
permissão para reiniciá-la. O Azure avalia custos com atraso. Discos
e IP podem continuar gerando custo depois da desalocação.
