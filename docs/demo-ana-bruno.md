# Demonstração local com Ana e Bruno

A demonstração protegida mostra Ana e Bruno no painel e usa os 20 diários
fictícios versionados em [knowledge_base/patient_demo](../knowledge_base/patient_demo/).
Cada checkout cria o próprio banco e o próprio cofre em `data/privacy/`.
Os arquivos locais do cofre, suas chaves e tokens ficam fora do Git.

## 1. Iniciar a API de privacidade

Na raiz do repositório, siga [Iniciar o serviço](api-local-pseudonimizacao.md#iniciar-o-serviço)
para sincronizar o extra `privacy`, instalar o modelo português, inicializar o
cofre e manter a API na porta 8001.

## 2. Carregar os diários fictícios

Em outro terminal, na raiz do repositório e com a API no ar:

```text
uv run --no-sync python -m privacy register-demo
uv run --no-sync python -m agents.copilot seed --privacy --synthetic
```

Isso habilita a leitura dos diários pelo Copiloto no modo **Trechos citados**.
Para preencher a roda com macrotemas e subtemas, siga o
[guia da integração](contrato-integracao-agentes.md#demonstração-local) para
preparar os artefatos e executar a análise dos diários pendentes. A síntese e a
extração de subtemas usam Ollama com `qwen3:4b`.

## 3. Abrir o painel

Em `ui/diario_paciente_next`, instale as dependências com `npm ci`. Inicie em
loopback com o modo de demonstração.

macOS e Linux:

```bash
DIARY_INTEGRATION_DEMO=1 npm run dev -- --hostname 127.0.0.1
```

Windows CMD:

```bat
set "DIARY_INTEGRATION_DEMO=1"
npm run dev -- --hostname 127.0.0.1
```

Abra <http://127.0.0.1:3000/psicologa>, selecione Ana ou Bruno e deixe o período
em **Todo o histórico**. No rodapé, em **Trechos citados**, envie `/diarios avós`
para verificar a busca e as referências. Se a lista estiver vazia, confira
se o Next foi iniciado com `DIARY_INTEGRATION_DEMO=1`. Se os pacientes aparecerem
sem diários, confirme que o seed foi executado na raiz do mesmo clone.
