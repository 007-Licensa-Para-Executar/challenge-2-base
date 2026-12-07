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
