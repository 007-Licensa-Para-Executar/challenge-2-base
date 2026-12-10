import { runIntegration } from "./dashboardBridge.js";

const STATE = Symbol.for("diario.protected_analysis_recovery");

function state() {
  if (!globalThis[STATE]) {
    globalThis[STATE] = {
      queue: Promise.resolve(), pending: new Map(), failures: 0, retryAfter: 0,
    };
  }
  return globalThis[STATE];
}

export function scheduleProtectedAnalysis(patient = null) {
  const current = state();
  const key = patient || "*";
  if (current.pending.has(key)) return current.pending.get(key);
  const operation = current.queue.then(async () => {
    if (Date.now() < current.retryAfter) return;
    try {
      // Startup recovery scans persisted UUIDv4 scopes; a patient write can target its own scope.
      const result = patient
        ? await runIntegration("analyze-pending", { patient })
        : await runIntegration("analyze-pending-all", {});
      if (result?.status === "busy") return;
      if (!["ok", "partial"].includes(result?.status) || !result.failures) {
        throw new Error("Recovery command did not return an analysis result.");
      }
      const hasFailures = Object.keys(result?.failures || {}).length > 0;
      if (hasFailures) {
        current.failures += 1;
        current.retryAfter = Date.now() + Math.min(30 * 60_000, 60_000 * (2 ** (current.failures - 1)));
      } else {
        current.failures = 0;
        current.retryAfter = 0;
      }
    } catch {
      current.failures += 1;
      current.retryAfter = Date.now() + Math.min(30 * 60_000, 60_000 * (2 ** (current.failures - 1)));
      console.error("Protected diary analysis recovery will retry after an operational failure.");
    }
  });
  const settled = operation.finally(() => current.pending.delete(key));
  current.pending.set(key, settled);
  current.queue = settled.catch(() => {});
  return settled;
}
