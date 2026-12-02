<#
.SYNOPSIS
Inicia a aplicação fullstack (Next.js + pipeline Python + SQLite) em modo produção no host Windows.
#>
[CmdletBinding()]
param(
    [switch]$Rebuild,
    [switch]$SkipBuild,
    [switch]$Warmup
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$AppDir = Join-Path $RepoRoot "ui\diario_paciente_next"

if (-not $env:REPO_ROOT) { $env:REPO_ROOT = $RepoRoot }

if (-not $env:PYTHON_EXECUTABLE) {
    $VenvWin = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    $VenvUnix = Join-Path $RepoRoot ".venv\bin\python"
    if (Test-Path $VenvWin) {
        $env:PYTHON_EXECUTABLE = $VenvWin
    } elseif (Test-Path $VenvUnix) {
        $env:PYTHON_EXECUTABLE = $VenvUnix
    } else {
        throw "Python .venv não encontrado em '$VenvWin'. Crie o ambiente com 'uv sync' ou defina PYTHON_EXECUTABLE."
    }
} elseif (-not (Test-Path $env:PYTHON_EXECUTABLE) -and -not (Get-Command $env:PYTHON_EXECUTABLE -ErrorAction SilentlyContinue)) {
    throw "PYTHON_EXECUTABLE inválido: '$($env:PYTHON_EXECUTABLE)'."
}

$RequiredModels = @(
    (Join-Path $RepoRoot "dist\emotion_classifier.joblib"),
    (Join-Path $RepoRoot "dist\best_theme_mlp.pt")
)
foreach ($artifact in $RequiredModels) {
    if (-not (Test-Path $artifact)) {
        throw "Artefato de modelo obrigatório ausente: '$artifact'. Execute o treinamento antes de iniciar em produção."
    }
}

$EmbedderArtifact = Join-Path $RepoRoot "dist\theme_embedder.joblib"
$LegacyVectorizer = Join-Path $RepoRoot "dist\tfidf_vectorizer.joblib"
if (-not (Test-Path $EmbedderArtifact) -and -not (Test-Path $LegacyVectorizer)) {
    throw "Nenhum embedder encontrado em 'dist\theme_embedder.joblib' ou 'dist\tfidf_vectorizer.joblib'."
}

if (-not $env:AUTH_DATABASE_PATH) { $env:AUTH_DATABASE_PATH = Join-Path $AppDir "data\auth.sqlite" }
if (-not $env:PORT) { $env:PORT = "3000" }
if (-not $env:HOSTNAME) { $env:HOSTNAME = "127.0.0.1" }
if (-not $env:DIARIO_PIPELINE_TIMEOUT_MS) { $env:DIARIO_PIPELINE_TIMEOUT_MS = "45000" }
if (-not $env:OLLAMA_EMOTION_TIMEOUT_MS) { $env:OLLAMA_EMOTION_TIMEOUT_MS = "8000" }
if (-not $env:ENABLE_OLLAMA_EMOTION) { $env:ENABLE_OLLAMA_EMOTION = "true" }
if (-not $env:REQUIRE_PSICOLOGA_AUTH) { $env:REQUIRE_PSICOLOGA_AUTH = "false" }

$HfHome = if ($env:HF_HOME) { $env:HF_HOME } else { Join-Path $HOME ".cache\huggingface" }
$HfModelCache = Join-Path $HfHome "hub\models--intfloat--multilingual-e5-small"
if ((Test-Path $HfModelCache) -and -not $env:HF_HUB_OFFLINE) {
    $env:HF_HUB_OFFLINE = "1"
    if (-not $env:TRANSFORMERS_OFFLINE) { $env:TRANSFORMERS_OFFLINE = "1" }
}

Push-Location $AppDir
$WarmupJob = $null
try {
    if (-not (Test-Path (Join-Path $AppDir "node_modules"))) {
        Write-Host "[start-prod] Instalando dependências Node.js (npm ci)..."
        npm ci
        if ($LASTEXITCODE -ne 0) { throw "Falha ao executar npm ci." }
    }

    $BuildIdPath = Join-Path $AppDir ".next\BUILD_ID"
    if (-not $SkipBuild -and ($Rebuild -or -not (Test-Path $BuildIdPath))) {
        Write-Host "[start-prod] Gerando build de produção (npm run build)..."
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Falha ao executar npm run build." }
    }

    if ($Warmup) {
        $ProbeHost = if ($env:HOSTNAME -eq "0.0.0.0") { "127.0.0.1" } else { $env:HOSTNAME }
        $WarmupUrl = "http://${ProbeHost}:$($env:PORT)/api/health?warmup=1"
        $WarmupJob = Start-Job -ScriptBlock {
            param($Url)
            for ($i = 0; $i -lt 30; $i++) {
                Start-Sleep -Seconds 1
                try {
                    $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 90 -UseBasicParsing
                    if ($resp.StatusCode -eq 200) { break }
                } catch {}
            }
        } -ArgumentList $WarmupUrl
    }

    Write-Host "[start-prod] Iniciando Next.js produção em http://$($env:HOSTNAME):$($env:PORT) (SQLite: $($env:AUTH_DATABASE_PATH))"
    npm run start -- -H $env:HOSTNAME -p $env:PORT
    exit $LASTEXITCODE
} finally {
    if ($WarmupJob) {
        Stop-Job $WarmupJob -ErrorAction SilentlyContinue | Out-Null
        Remove-Job $WarmupJob -Force -ErrorAction SilentlyContinue | Out-Null
    }
    Pop-Location
}
