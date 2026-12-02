import { callPythonWorker, resolvePythonExecutable, runPythonOneShot } from "./pythonRuntime.js";

export { resolvePythonExecutable };

export async function runDashboardCli(command, payload, timeoutMs = 45000) {
  return callPythonWorker(command, payload ?? {}, timeoutMs);
}

export async function runIntegration(command, payload) {
  const result = await runPythonOneShot("agents.copilot.integration_cli", [command], {
    stdinText: JSON.stringify(payload ?? {}),
  });
  if (result.error || result.timedOut || result.code !== 0) {
    throw new Error("O serviço de integração não concluiu a operação.");
  }
  try {
    return JSON.parse(result.stdout);
  } catch {
    throw new Error("O serviço de integração retornou uma resposta inválida.");
  }
}
