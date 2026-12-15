import fs from "node:fs";
import path from "node:path";

const JOBLIB = "emotion_classifier.joblib";
const DEFAULT_REL = "dist";
const BASELINE_TFIDF_REL = "dist/emotion-v2/baseline_tfidf";

const PROFILE_DIRS = {
  baseline_tfidf: BASELINE_TFIDF_REL,
  "baseline-tfidf": BASELINE_TFIDF_REL,
};

const DIR_LABELS = {
  [DEFAULT_REL]: "default",
  [BASELINE_TFIDF_REL]: "baseline-tfidf",
};

function resolveRepoRoot() {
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

function normalizeRel(absPath, rootDir) {
  const rel = path.relative(rootDir, absPath).split(path.sep).join("/");
  return rel || ".";
}

export function labelForEmotionDir(modelDir, rootDir = resolveRepoRoot()) {
  const rel = normalizeRel(path.resolve(modelDir), path.resolve(rootDir));
  if (DIR_LABELS[rel]) return DIR_LABELS[rel];
  for (const [known, label] of Object.entries(DIR_LABELS)) {
    if (rel === known || rel.endsWith(`/${known}`) || rel.endsWith(known)) {
      return label;
    }
  }
  return "custom";
}

export function resolveEmotionModelDir(rootDir = resolveRepoRoot(), env = process.env) {
  const rawDir = String(env.EMOTION_MODEL_DIR || "").trim();
  const rawProfile = String(env.EMOTION_MODEL_PROFILE || "").trim().toLowerCase();
  const configuredExplicitly = Boolean(rawDir || rawProfile);

  let modelDir;
  if (rawDir) {
    modelDir = path.isAbsolute(rawDir) ? rawDir : path.join(rootDir, rawDir);
  } else if (rawProfile) {
    const mapped = PROFILE_DIRS[rawProfile];
    if (!mapped) {
      const known = Object.keys(PROFILE_DIRS).sort().join(", ");
      throw new Error(`EMOTION_MODEL_PROFILE inválido: ${rawProfile}. Use um de: ${known}.`);
    }
    modelDir = path.join(rootDir, mapped);
  } else {
    modelDir = path.join(rootDir, DEFAULT_REL);
  }

  modelDir = path.resolve(modelDir);
  return {
    rootDir: path.resolve(rootDir),
    modelDir,
    selected: labelForEmotionDir(modelDir, rootDir),
    configuredExplicitly,
    allowsContingencyFallback: !configuredExplicitly,
  };
}

export function resolveEmotionArtifactPaths(rootDir = resolveRepoRoot(), env = process.env) {
  const base = resolveEmotionModelDir(rootDir, env);
  return {
    ...base,
    modelPath: path.join(base.modelDir, JOBLIB),
  };
}

export function validateEmotionArtifacts(paths = resolveEmotionArtifactPaths()) {
  if (!fs.existsSync(paths.modelPath)) {
    throw new Error(
      `Artefato emocional ausente para '${paths.selected}': ${JOBLIB}. ` +
        "Verifique EMOTION_MODEL_DIR / EMOTION_MODEL_PROFILE. " +
        "Não há fallback silencioso para a contingência de 14 frases.",
    );
  }
  return { ...paths, ready: true };
}

export function emotionPublicStatus(env = process.env) {
  let paths;
  try {
    paths = resolveEmotionArtifactPaths(resolveRepoRoot(), env);
  } catch (err) {
    return {
      status: {
        selected: "unknown",
        configuredExplicitly: true,
        ready: false,
        compatible: false,
        error: err instanceof Error ? err.message : String(err),
      },
      artifacts: { emotionModel: false },
    };
  }

  let ready = false;
  let compatible = null;
  let error = null;
  try {
    if (paths.configuredExplicitly) {
      validateEmotionArtifacts(paths);
      ready = true;
      compatible = true;
    } else if (fs.existsSync(paths.modelPath)) {
      ready = true;
      compatible = true;
    } else {
      // Modo padrão: contingência disponível sem joblib.
      ready = true;
      compatible = true;
    }
  } catch (err) {
    ready = false;
    compatible = false;
    error = err instanceof Error ? err.message : String(err);
  }

  const status = {
    selected: paths.selected,
    configuredExplicitly: paths.configuredExplicitly,
    ready,
  };
  if (compatible !== null) status.compatible = compatible;
  if (error) status.error = error;

  return {
    status,
    artifacts: {
      emotionModel: fs.existsSync(paths.modelPath),
    },
  };
}
