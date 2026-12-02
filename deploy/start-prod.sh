#!/usr/bin/env bash
set -euo pipefail

REBUILD=0
SKIP_BUILD=0
WARMUP=0

for arg in "$@"; do
  case "$arg" in
    --rebuild) REBUILD=1 ;;
    --skip-build) SKIP_BUILD=1 ;;
    --warmup) WARMUP=1 ;;
    *)
      echo "Uso: $0 [--rebuild] [--skip-build] [--warmup]" >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="$REPO_ROOT/ui/diario_paciente_next"

export REPO_ROOT="${REPO_ROOT}"

if [ -z "${PYTHON_EXECUTABLE:-}" ]; then
  if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
    export PYTHON_EXECUTABLE="$REPO_ROOT/.venv/bin/python"
  elif [ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]; then
    export PYTHON_EXECUTABLE="$REPO_ROOT/.venv/Scripts/python.exe"
  else
    echo "Erro: ambiente Python .venv não encontrado em '$REPO_ROOT/.venv'. Execute 'uv sync' ou defina PYTHON_EXECUTABLE." >&2
    exit 1
  fi
fi

for artifact in "$REPO_ROOT/dist/emotion_classifier.joblib" "$REPO_ROOT/dist/best_theme_mlp.pt"; do
  if [ ! -f "$artifact" ]; then
    echo "Erro: artefato obrigatório ausente: $artifact" >&2
    exit 1
  fi
done

if [ ! -f "$REPO_ROOT/dist/theme_embedder.joblib" ] && [ ! -f "$REPO_ROOT/dist/tfidf_vectorizer.joblib" ]; then
  echo "Erro: nenhum embedder encontrado em dist/theme_embedder.joblib ou dist/tfidf_vectorizer.joblib." >&2
  exit 1
fi

export AUTH_DATABASE_PATH="${AUTH_DATABASE_PATH:-$APP_DIR/data/auth.sqlite}"
export PORT="${PORT:-3000}"
export HOSTNAME="${HOSTNAME:-127.0.0.1}"
export DIARIO_PIPELINE_TIMEOUT_MS="${DIARIO_PIPELINE_TIMEOUT_MS:-45000}"
export OLLAMA_EMOTION_TIMEOUT_MS="${OLLAMA_EMOTION_TIMEOUT_MS:-8000}"
export ENABLE_OLLAMA_EMOTION="${ENABLE_OLLAMA_EMOTION:-true}"
export REQUIRE_PSICOLOGA_AUTH="${REQUIRE_PSICOLOGA_AUTH:-false}"

HF_CACHE_DIR="${HF_HOME:-$HOME/.cache/huggingface}"
if [ -d "$HF_CACHE_DIR/hub/models--intfloat--multilingual-e5-small" ] && [ -z "${HF_HUB_OFFLINE:-}" ]; then
  export HF_HUB_OFFLINE=1
  export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"
fi

cd "$APP_DIR"

if [ ! -d "$APP_DIR/node_modules" ]; then
  echo "[start-prod] Instalando dependências Node.js (npm ci)..."
  npm ci
fi

if [ "$SKIP_BUILD" -eq 0 ] && { [ "$REBUILD" -eq 1 ] || [ ! -f "$APP_DIR/.next/BUILD_ID" ]; }; then
  echo "[start-prod] Gerando build de produção (npm run build)..."
  npm run build
fi

WARMUP_PID=""
cleanup() {
  if [ -n "$WARMUP_PID" ]; then
    kill "$WARMUP_PID" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT INT TERM

if [ "$WARMUP" -eq 1 ]; then
  PROBE_HOST="$HOSTNAME"
  if [ "$PROBE_HOST" = "0.0.0.0" ]; then
    PROBE_HOST="127.0.0.1"
  fi
  (
    for _ in $(seq 1 30); do
      sleep 1
      if curl -fsS --max-time 90 "http://${PROBE_HOST}:${PORT}/api/health?warmup=1" >/dev/null 2>&1; then
        echo "[start-prod] Worker Python aquecido via /api/health?warmup=1"
        break
      fi
    done
  ) &
  WARMUP_PID=$!
fi

echo "[start-prod] Iniciando Next.js produção em http://${HOSTNAME}:${PORT} (SQLite: ${AUTH_DATABASE_PATH})"
npm run start -- -H "$HOSTNAME" -p "$PORT"
