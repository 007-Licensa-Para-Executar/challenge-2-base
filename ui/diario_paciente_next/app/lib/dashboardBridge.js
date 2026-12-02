import {
  callPythonWorker,
  resolvePythonExecutable,
  runPythonOneShot,
} from "./pythonRuntime.js";

export { resolvePythonExecutable };

export async function runDashboardCli(command, payload, timeoutMs = 45000) {
  return callPythonWorker(command, payload ?? {}, timeoutMs);
}

export async function runOrchestratorCli(command, payload, timeoutMs = 45000) {
  const result = await runPythonOneShot(
    "agents.orchestrator.integration_cli",
    [command],
    {
      stdinText: JSON.stringify(payload ?? {}),
      timeoutMs,
    },
  );
  if (result.timedOut) throw new Error("Timeout ao executar o fluxo protegido.");
  if (result.error) throw new Error("Não foi possível iniciar o fluxo protegido.");
  if (result.code !== 0) {
    throw new Error("Falha no fluxo protegido; nenhum resultado foi inventado.");
  }
  return JSON.parse(result.stdout.trim());
}
