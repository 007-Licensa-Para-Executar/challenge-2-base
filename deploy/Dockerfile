# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim AS node_base

FROM python:3.12-slim-bookworm

# Runtime Node.js 22 + npm/npx compatível com Debian Bookworm
COPY --from=node_base /usr/local/bin/node /usr/local/bin/node
COPY --from=node_base /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgomp1 poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HF_HOME=/opt/hf-cache \
    HF_HUB_DISABLE_TELEMETRY=1

# Instala dependências Python declaradas no pyproject.toml (PyTorch CPU evita camadas CUDA)
COPY pyproject.toml /app/pyproject.toml
RUN python -c "import tomllib, subprocess, sys; deps = tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']; subprocess.check_call([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', '--index-url', 'https://download.pytorch.org/whl/cpu', 'torch>=2.2,<3']); subprocess.check_call([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', *deps])"

# Pré-baixa intfloat/multilingual-e5-small em HF_HOME para operar 100% offline em runtime
RUN mkdir -p /opt/hf-cache \
    && python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small')"

# Dependências e build de produção do Next.js 16
COPY ui/diario_paciente_next/package.json ui/diario_paciente_next/package-lock.json /app/ui/diario_paciente_next/
RUN cd /app/ui/diario_paciente_next && npm ci

COPY ui/diario_paciente_next /app/ui/diario_paciente_next
RUN cd /app/ui/diario_paciente_next && npm run build && npm prune --omit=dev

# Pipeline Python, taxonomia, privacidade e artefatos treinados
COPY models /app/models
COPY agents /app/agents
COPY app /app/app
COPY security /app/security
COPY data/__init__.py data/taxonomy.py /app/data/
COPY knowledge_base/patient_demo/diaries.jsonl /app/knowledge_base/patient_demo/
COPY knowledge_base/literature /app/knowledge_base/literature
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-tiny', revision='d90ca5fe260221311c53c58e660288d3deb8d356', local_dir='/app/data/models/faster-whisper-tiny', allow_patterns=['config.json', 'model.bin', 'tokenizer.json', 'vocabulary.*'])"
COPY privacy /app/privacy
COPY dist /app/dist

RUN mkdir -p /data

ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    REPO_ROOT=/app \
    PYTHON_EXECUTABLE=/usr/local/bin/python \
    AUTH_DATABASE_PATH=/data/auth.sqlite \
    DIARIO_PIPELINE_TIMEOUT_MS=45000 \
    OLLAMA_EMOTION_TIMEOUT_MS=8000 \
    ENABLE_OLLAMA_EMOTION=true \
    COOKIE_SECURE=false \
    REQUIRE_PSICOLOGA_AUTH=false \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    NEXT_TELEMETRY_DISABLED=1

VOLUME ["/data"]
EXPOSE 3000

WORKDIR /app/ui/diario_paciente_next

HEALTHCHECK --interval=30s --timeout=30s --start-period=60s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:' + (process.env.PORT || 3000) + '/api/health').then((r) => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["sh", "-c", "exec npm run start -- -H \"${HOSTNAME:-0.0.0.0}\" -p \"${PORT:-3000}\""]
