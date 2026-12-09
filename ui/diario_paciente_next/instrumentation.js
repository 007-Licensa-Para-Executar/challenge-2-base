export async function register() {
  if (process.env.NEXT_RUNTIME !== "nodejs" || process.env.DIARY_HOSTED_DEMO !== "1") return;

  const { scheduleProtectedAnalysis } = await import("./app/lib/analysisRecovery.js");
  void scheduleProtectedAnalysis();
  const timer = setInterval(() => void scheduleProtectedAnalysis(), 5 * 60_000);
  timer.unref?.();
}
