# Deploy em Produção — Diário Emocional (Fullstack Next.js + Python + SQLite)

Este diretório reúne os artefatos de empacotamento e inicialização em produção do sistema `ui/diario_paciente_next` integrado ao pipeline Python (`models.emotion_cli`, `agents.extractor.dashboard_cli`, `agents/copilot`, `agents.orchestrator.integration_cli`, `privacy/`) e ao banco SQLite (`auth.sqlite`).

## Pré-requisitos e Artefatos Obrigatórios

1. **Runtime:** Node.js `>=22.13` (necessário para `node:sqlite`) e Python `3.12`.
2. **Ambiente Python (`.venv` na raiz do repositório):**
   - Crie/sincronize com `uv sync` (ou `pip install -e .`).
3. **Artefatos de modelos treinados em `dist/`:**
   - `dist/emotion_classifier.joblib` (classificador de emoções)
   - `dist/best_theme_mlp.pt` (MLP temático)
   - `dist/theme_embedder.joblib` (ou fallback legado `dist/tfidf_vectorizer.joblib`)
4. **Cache HuggingFace (`intfloat/multilingual-e5-small`):**
   - No primeiro uso online (ou durante o build Docker), `sentence-transformers` baixa `intfloat/multilingual-e5-small` para `HF_HOME` (`~/.cache/huggingface` no host, `/opt/hf-cache` no container).
   - Com o cache populado, defina `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1` para evitar chamadas de rede em runtime.

## Opção 1: Execução em Produção no Host

### Build e inicialização manual

```bash
cd ui/diario_paciente_next
npm ci
npm run build
npm run start
```

### Scripts reproduzíveis (`start-prod.ps1` / `start-prod.sh`)

Validam `.venv` e os artefatos em `dist/`, geram o build se `.next/BUILD_ID` não existir, configuram padrões seguros e sobem `next start`:

- **Windows (PowerShell):**
  ```powershell
  .\deploy\start-prod.ps1 -Warmup
  # Flags opcionais: -Rebuild, -SkipBuild, -Warmup
  ```
- **Linux / macOS:**
  ```bash
  chmod +x deploy/start-prod.sh
  ./deploy/start-prod.sh --warmup
  # Flags opcionais: --rebuild, --skip-build, --warmup
  ```

## Opção 2: Container Docker (`deploy/Dockerfile` e `deploy/docker-compose.yml`)

A imagem instala Node 22 + Python 3.12 (PyTorch CPU), `ffmpeg`, `libgomp1` e `poppler-utils`, pré-baixa `intfloat/multilingual-e5-small` em `/opt/hf-cache` e `Systran/faster-whisper-tiny` em `/app/data/models/faster-whisper-tiny`, compila `ui/diario_paciente_next`, configura `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` e expõe a porta `3000` com `HEALTHCHECK` em `/api/health`.

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

- **Volume SQLite:** `diario_sqlite:/data` persiste `AUTH_DATABASE_PATH=/data/auth.sqlite`.
- **Cache HuggingFace opcional:** o cache já vem embarcado em `/opt/hf-cache`; para sobrescrever com um volume externo pré-populado, descomente o mount em `deploy/docker-compose.yml` (`HF_HOST_CACHE`).

### Retenção de imagens da VM hospedada

`azure-image-retention.sh` lista por padrão imagens GHCR hospedadas sem uso,
sem removê-las. A promoção aplica a limpeza sob o lock de produção antes do
pull e preserva a imagem ativa, a imagem de rollback registrada e as imagens
referenciadas por containers. Depois de uma promoção saudável, o script é
instalado na VM como `/usr/local/sbin/diario-image-retention`. A configuração
manual do timer diário, executado após revisão prévia do dry-run, está em
`azure-production.md`.

## Persistência e Backup do SQLite

O banco usa `PRAGMA journal_mode = WAL` e `PRAGMA foreign_keys = ON`.
- **No host:** padrão `ui/diario_paciente_next/data/auth.sqlite` (configurável via `AUTH_DATABASE_PATH`).
- **No Docker:** `/data/auth.sqlite` no volume `diario_sqlite`.
- **Backup consistente a quente (com WAL):**
  ```bash
  sqlite3 /caminho/para/auth.sqlite ".backup '/caminho/para/backup-auth.sqlite'"
  ```

## Variáveis de Ambiente

Veja todos os parâmetros documentados em `.env.example` na raiz do repositório:

- `AUTH_DATABASE_PATH`: caminho do arquivo SQLite (`data/auth.sqlite` no app ou `/data/auth.sqlite` no Docker).
- `REPO_ROOT` / `PYTHON_EXECUTABLE`: raiz do repositório e interpretador Python 3.12.
- `DIARIO_PIPELINE_TIMEOUT_MS` (`45000`) / `OLLAMA_EMOTION_TIMEOUT_MS` (`8000`) / `ENABLE_OLLAMA_EMOTION` (`true`).
- `COOKIE_SECURE`: deixe vazio (auto via `x-forwarded-proto`/`https://`) ou `false` em HTTP local; use `true` atrás de proxy TLS.
- `REQUIRE_PSICOLOGA_AUTH` (`false`) / `PSICOLOGA_ACCESS_TOKEN`: guarda opcional por token (`Authorization: Bearer ...` ou `x-psicologa-token`) para `/api/psicologa/*`.
- `HF_HOME`, `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`: cache e modo offline do modelo SBERT.
- `PORT` (`3000`) / `HOSTNAME` (`127.0.0.1` no host, `0.0.0.0` no Docker).

## Verificação Pós-Deploy

1. Confirme o build e a subida do servidor (`npm run build` e `npm run start`).
2. Verifique saúde e pré-aquecimento do worker Python (`EmotionDiaryPredictor` + `ClinicalThemePredictor` / SBERT):
   ```bash
   curl -fsS "http://127.0.0.1:3000/api/health?warmup=1"
   ```
   Resposta esperada: HTTP `200` com `{"ok":true,"db":"ok",...,"workerWarm":true}`.
3. Valide o acesso às rotas `/`, `/cadastro`, `/diario`, `/psicologa` e `/psicologa/impactbench`.
