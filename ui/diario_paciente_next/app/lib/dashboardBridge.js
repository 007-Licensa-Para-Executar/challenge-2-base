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
  try {
    return JSON.parse(result.stdout.trim());
  } catch {
    throw new Error("O fluxo protegido retornou uma resposta inválida.");
  }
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
