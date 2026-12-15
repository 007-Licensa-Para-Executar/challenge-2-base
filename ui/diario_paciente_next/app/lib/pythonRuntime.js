import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  resolveEmotionArtifactPaths,
  validateEmotionArtifacts,
} from "./emotionArtifacts.js";
import { validateThemeArtifacts } from "./themeArtifacts.js";

const WORKER_STATE_KEY = Symbol.for("diario_paciente.python_worker_state");
const MAX_STDERR_TAIL = 4096;

function getWorkerState() {
  if (!globalThis[WORKER_STATE_KEY]) {
    globalThis[WORKER_STATE_KEY] = {
      child: null,
      buffer: "",
      stderrTail: "",
      activeRequest: null,
      pendingCount: 0,
      queue: Promise.resolve(),
      warm: false,
      shutdownHookRegistered: false,
    };
  }
  return globalThis[WORKER_STATE_KEY];
}

export function resolveRepoRoot() {
  const configured = process.env.REPO_ROOT?.trim();
  if (configured) return path.resolve(configured);

  let current = path.resolve(process.cwd());
  for (let depth = 0; depth < 8; depth += 1) {
    if (
      fs.existsSync(path.join(current, "pyproject.toml")) &&
      fs.existsSync(path.join(current, "agents"))
    ) {
      return current;
    }
    const parent = path.dirname(current);
    if (parent === current) break;
    current = parent;
  }

  return path.resolve(process.cwd(), "..", "..");
}

export function resolvePythonExecutable() {
  const rootDir = resolveRepoRoot();
  const configured = process.env.PYTHON_EXECUTABLE?.trim();
  if (configured) {
    return { pythonExec: configured, rootDir };
  }

  const venvWin = path.join(rootDir, ".venv", "Scripts", "python.exe");
  const venvUnix = path.join(rootDir, ".venv", "bin", "python");
  const candidates = process.platform === "win32" ? [venvWin, venvUnix] : [venvUnix, venvWin];

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return { pythonExec: candidate, rootDir };
    }
  }

  return { pythonExec: "python", rootDir };
}

function hasLocalHfModelCache() {
  const hfHome = process.env.HF_HOME?.trim() || path.join(os.homedir(), ".cache", "huggingface");
  const hubDir = path.join(hfHome, "hub");
  return (
    fs.existsSync(path.join(hubDir, "models--intfloat--multilingual-e5-small")) ||
    fs.existsSync(path.join(hfHome, "models--intfloat--multilingual-e5-small"))
  );
}

export function buildPythonEnv(extraEnv = {}) {
  const env = {
    ...process.env,
    PYTHONIOENCODING: "utf-8",
    PYTHONUTF8: "1",
    SCIPY_ARRAY_API: "0",
    ...extraEnv,
  };

  if (env.HF_HUB_OFFLINE === undefined && hasLocalHfModelCache()) {
    env.HF_HUB_OFFLINE = "1";
  }
  if (env.TRANSFORMERS_OFFLINE === undefined && env.HF_HUB_OFFLINE === "1") {
    env.TRANSFORMERS_OFFLINE = "1";
  }

  return env;
}

function setWorkerIdle(child, idle) {
  if (!child) return;
  if (idle) {
    child.stdout?.pause?.();
    child.unref?.();
    child.stdin?.unref?.();
    child.stdout?.unref?.();
    child.stderr?.unref?.();
  } else {
    child.ref?.();
    child.stdin?.ref?.();
    child.stdout?.ref?.();
    child.stderr?.ref?.();
    child.stdout?.resume?.();
  }
}

function syncIdleState(state) {
  if (state.child && state.activeRequest === null && state.pendingCount === 0) {
    setWorkerIdle(state.child, true);
  }
}

function rejectActiveRequest(state, error) {
  const active = state.activeRequest;
  if (!active) return;
  state.activeRequest = null;
  clearTimeout(active.timer);
  active.reject(error);
}

function resetWorker(state, reasonError = null) {
  const child = state.child;
  state.child = null;
  state.buffer = "";
  state.warm = false;

  if (child && !child.killed) {
    try {
      child.kill();
    } catch {}
  }

  if (reasonError) {
    rejectActiveRequest(state, reasonError);
  }
}

function ensureShutdownHook(state) {
  if (state.shutdownHookRegistered) return;
  state.shutdownHookRegistered = true;

  const cleanup = () => {
    if (state.child && !state.child.killed) {
      try {
        state.child.kill();
      } catch {}
    }
  };

  process.once("exit", cleanup);
  for (const sig of ["SIGINT", "SIGTERM"]) {
    process.once(sig, () => {
      cleanup();
      if (process.listenerCount(sig) === 0) {
        process.kill(process.pid, sig);
      }
    });
  }
}

function handleStdoutChunk(state, chunk) {
  state.buffer += chunk;

  let newlineIndex = state.buffer.indexOf("\n");
  while (newlineIndex !== -1) {
    const line = state.buffer.slice(0, newlineIndex).trim();
    state.buffer = state.buffer.slice(newlineIndex + 1);

    if (line) {
      let msg = null;
      try {
        msg = JSON.parse(line);
      } catch {
        // Ignora linhas não-JSON eventuais emitidas por bibliotecas terceiras.
      }

      if (msg && typeof msg === "object" && state.activeRequest && msg.id === state.activeRequest.id) {
        const active = state.activeRequest;
        state.activeRequest = null;
        clearTimeout(active.timer);

        if (msg.ok === false) {
          active.reject(new Error(msg.error || `Worker Python falhou ao executar ${active.command}.`));
        } else {
          active.resolve(msg.result !== undefined ? msg.result : msg);
        }
      }
    }

    newlineIndex = state.buffer.indexOf("\n");
  }
}

function ensureWorker(state) {
  if (state.child && state.child.exitCode === null && !state.child.killed) {
    return state.child;
  }

  const { pythonExec, rootDir } = resolvePythonExecutable();
  // Valida artefatos da versão configurada antes de subir o worker (sem fallback silencioso).
  validateThemeArtifacts();
  const emotionPaths = resolveEmotionArtifactPaths(rootDir);
  if (emotionPaths.configuredExplicitly) {
    validateEmotionArtifacts(emotionPaths);
  }

  ensureShutdownHook(state);
  state.buffer = "";
  state.stderrTail = "";
  state.warm = false;

  const child = spawn(pythonExec, ["-u", "-m", "agents.extractor.dashboard_cli", "serve"], {
    cwd: rootDir,
    env: buildPythonEnv(),
    stdio: ["pipe", "pipe", "pipe"],
  });

  state.child = child;
  child.stdout.setEncoding("utf-8");
  child.stderr.setEncoding("utf-8");

  child.stdout.on("data", (chunk) => {
    if (state.child !== child) return;
    handleStdoutChunk(state, chunk);
  });

  child.stderr.on("data", (chunk) => {
    if (state.child !== child) return;
    state.stderrTail = (state.stderrTail + chunk).slice(-MAX_STDERR_TAIL);
  });

  child.stdin.on("error", (err) => {
    if (state.child !== child) return;
    resetWorker(state, new Error(`Falha no pipe de entrada do worker Python: ${err.message}`));
  });

  child.on("error", (err) => {
    if (state.child !== child) return;
    resetWorker(state, err);
  });

  child.on("close", (code, signal) => {
    if (state.child !== child) return;
    const detail = state.stderrTail.trim();
    const message = detail || `Worker Python encerrou inesperadamente (código ${code ?? signal ?? "desconhecido"}).`;
    resetWorker(state, new Error(message));
  });

  setWorkerIdle(child, true);
  return child;
}

function runWorkerCommand(command, payload, timeoutMs) {
  const state = getWorkerState();
  const effectiveTimeout = Math.max(250, Number(timeoutMs) || 45000);

  return new Promise((resolve, reject) => {
    let child;
    try {
      child = ensureWorker(state);
      setWorkerIdle(child, false);
    } catch (err) {
      reject(err);
      return;
    }

    const id = randomUUID();
    const timer = setTimeout(() => {
      if (state.activeRequest?.id !== id) return;
      resetWorker(
        state,
        new Error(`Timeout ao executar dashboard_cli (${command}) após ${effectiveTimeout}ms.`),
      );
    }, effectiveTimeout);

    state.activeRequest = {
      id,
      command,
      resolve: (value) => {
        if (command === "warmup") state.warm = true;
        resolve(value);
      },
      reject,
      timer,
    };

    try {
      const line = `${JSON.stringify({ id, command, payload: payload ?? {} })}\n`;
      child.stdin.write(line, "utf-8");
    } catch (err) {
      resetWorker(state, err);
    }
  });
}

export function callPythonWorker(command, payload = {}, timeoutMs = 45000) {
  const state = getWorkerState();
  state.pendingCount += 1;

  const run = async () => {
    try {
      return await runWorkerCommand(command, payload, timeoutMs);
    } catch (error) {
      const isStaleReportWorker =
        command === "extract-report" &&
        /(?:Comando|Command) desconhecido|Unknown command/i.test(String(error?.message || error));
      if (!isStaleReportWorker) throw error;

      resetWorker(state);
      return runWorkerCommand(command, payload, timeoutMs);
    }
  };
  const task = state.queue.then(run, run).finally(() => {
    state.pendingCount = Math.max(0, state.pendingCount - 1);
    syncIdleState(state);
  });
  state.queue = task.catch(() => {});
  return task;
}

export async function warmupPythonWorker(timeoutMs = 90000) {
  return callPythonWorker("warmup", {}, timeoutMs);
}

export function isPythonWorkerWarm() {
  const state = getWorkerState();
  return Boolean(state.child && state.child.exitCode === null && !state.child.killed && state.warm);
}

export function resetPythonWorker() {
  resetWorker(getWorkerState(), new Error("Worker Python reiniciado manualmente."));
}

export const shutdownPythonWorker = resetPythonWorker;

export function runPythonOneShot(
  moduleName,
  args = [],
  { stdinText = null, timeoutMs = 180000, env = {} } = {},
) {
  const { pythonExec, rootDir } = resolvePythonExecutable();
  const effectiveTimeout = Math.max(250, Number(timeoutMs) || 180000);

  return new Promise((resolve) => {
    let child;
    let stdout = "";
    let stderr = "";
    let settled = false;

    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };

    const timer = setTimeout(() => {
      if (child && !child.killed) {
        try {
          child.kill();
        } catch {}
      }
      finish({ code: null, stdout, stderr, timedOut: true, error: null });
    }, effectiveTimeout);

    try {
      child = spawn(pythonExec, ["-m", moduleName, ...args], {
        cwd: rootDir,
        env: buildPythonEnv(env),
      });

      child.stdout.setEncoding("utf-8");
      child.stderr.setEncoding("utf-8");
      child.stdout.on("data", (chunk) => { stdout += chunk; });
      child.stderr.on("data", (chunk) => { stderr += chunk; });

      child.on("error", (error) => {
        finish({ code: null, stdout, stderr, timedOut: false, error });
      });

      child.stdin.on("error", (error) => {
        finish({ code: null, stdout, stderr, timedOut: false, error });
      });

      child.on("close", (code) => {
        finish({ code, stdout, stderr, timedOut: false, error: null });
      });

      if (stdinText !== null && stdinText !== undefined) {
        child.stdin.end(String(stdinText), "utf-8");
      } else {
        child.stdin.end();
      }
    } catch (error) {
      finish({ code: null, stdout, stderr, timedOut: false, error });
    }
  });
}
