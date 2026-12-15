/**
 * Joint heuristic profile resolution (mirrors models.emotion_predictor.resolve_heuristic_revisions).
 * Independent of EMOTION_MODEL_PROFILE. No silent conflict precedence.
 */

const REVISION_ENABLED = new Set(["revised", "v1", "experimental", "1", "true", "yes", "on"]);
const PROFILE_DEFAULT = new Set(["", "default", "flags", "none"]);
const PROFILE_ORIGINAL = new Set(["original", "orig"]);
const PROFILE_R134 = new Set(["revised_r134", "r134", "revised-r134"]);

function revisionFromRaw(raw) {
  const key = String(raw || "")
    .trim()
    .toLowerCase();
  return REVISION_ENABLED.has(key) ? "revised" : "original";
}

function normalizeProfileName(raw) {
  const key = String(raw || "")
    .trim()
    .toLowerCase();
  if (PROFILE_DEFAULT.has(key)) return null;
  if (PROFILE_ORIGINAL.has(key)) return "original";
  if (PROFILE_R134.has(key)) return "revised_r134";
  throw new Error(
    `EMOTION_HEURISTIC_PROFILE desconhecido: ${JSON.stringify(raw)}. Use: original, revised_r134 (ou vazio/default).`,
  );
}

const R5_ORIGINAL = new Set(["", "original", "orig", "default", "off", "false", "0", "no"]);
const R5_ENABLED = new Set(["revised", "v1", "experimental", "1", "true", "yes", "on"]);

/**
 * R5 is independent of EMOTION_HEURISTIC_PROFILE / revised_r134.
 * @param {NodeJS.ProcessEnv | Record<string, string | undefined>} [env]
 * @returns {"original" | "revised"}
 */
export function resolveEmotionR5Revision(env = process.env) {
  const raw = String(env.EMOTION_R5_REVISION || "")
    .trim()
    .toLowerCase();
  if (R5_ORIGINAL.has(raw)) return "original";
  if (R5_ENABLED.has(raw)) return "revised";
  throw new Error(
    `EMOTION_R5_REVISION inválido: ${JSON.stringify(raw)}. Use "original", "revised" ou deixe ausente.`,
  );
}

/**
 * @param {NodeJS.ProcessEnv | Record<string, string | undefined>} [env]
 * @returns {{ profile: string, r1: string, r3: string, r4: string, r5: string }}
 */
export function resolveEmotionHeuristicProfile(env = process.env) {
  const profile = normalizeProfileName(env.EMOTION_HEURISTIC_PROFILE || "");
  const specs = [
    ["r1", "EMOTION_R1_REVISION"],
    ["r3", "EMOTION_R3_REVISION"],
    ["r4", "EMOTION_R4_REVISION"],
  ];
  const resolved = {};
  const explicit = {};
  for (const [name, envKey] of specs) {
    const raw = String(env[envKey] || "")
      .trim()
      .toLowerCase();
    explicit[name] = Boolean(raw);
    resolved[name] = revisionFromRaw(raw);
  }
  const r5 = resolveEmotionR5Revision(env);

  if (profile == null) {
    return {
      profile: "default",
      r1: resolved.r1,
      r3: resolved.r3,
      r4: resolved.r4,
      r5,
    };
  }

  const expected = profile === "revised_r134" ? "revised" : "original";
  for (const [name, envKey] of specs) {
    if (explicit[name] && resolved[name] !== expected) {
      throw new Error(
        `Conflito heurístico: EMOTION_HEURISTIC_PROFILE=${profile} exige ${name}=${expected}, mas ${envKey}=${resolved[name]}.`,
      );
    }
  }
  // revised_r134 does not activate R5; r5 stays from EMOTION_R5_REVISION only.
  return { profile, r1: expected, r3: expected, r4: expected, r5 };
}

/**
 * Public health-safe heuristic status (no paths/secrets).
 * @param {NodeJS.ProcessEnv | Record<string, string | undefined>} [env]
 */
export function emotionHeuristicPublicStatus(env = process.env) {
  try {
    const cfg = resolveEmotionHeuristicProfile(env);
    return {
      selected: cfg.profile,
      r1: cfg.r1,
      r3: cfg.r3,
      r4: cfg.r4,
      r5: cfg.r5,
      ready: true,
      compatible: true,
    };
  } catch (err) {
    return {
      selected: "unknown",
      r1: "unknown",
      r3: "unknown",
      r4: "unknown",
      r5: "unknown",
      ready: false,
      compatible: false,
      error: err instanceof Error ? err.message : String(err),
    };
  }
}
