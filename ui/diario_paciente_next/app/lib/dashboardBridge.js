import { callPythonWorker, resolvePythonExecutable } from "./pythonRuntime.js";

export { resolvePythonExecutable };

export async function runDashboardCli(command, payload, timeoutMs = 45000) {
  return callPythonWorker(command, payload ?? {}, timeoutMs);
}
