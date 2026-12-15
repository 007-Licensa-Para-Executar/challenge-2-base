import fs from "node:fs";
import path from "node:path";

const WEIGHTS = "best_theme_mlp.pt";
const EMBEDDER = "theme_embedder.joblib";
const LEGACY = "tfidf_vectorizer.joblib";
const CLASSES = "theme_classes.json";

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

const PROFILE_DIRS = {
  v1: "dist",
  "theme-v1": "dist",
  v2_balanced: "dist/theme-v2/balanced",
  "theme-v2-balanced": "dist/theme-v2/balanced",
  v2_none: "dist/theme-v2/none",
  "theme-v2-none": "dist/theme-v2/none",
};

const DIR_LABELS = {
  dist: "v1",
  "dist/theme-v2/balanced": "theme-v2-balanced",
  "dist/theme-v2/none": "theme-v2-none",
};

function normalizeRel(absPath, rootDir) {
  const rel = path.relative(rootDir, absPath).split(path.sep).join("/");
  return rel || ".";
}

export function labelForThemeDir(modelDir, rootDir = resolveRepoRoot()) {
  const rel = normalizeRel(path.resolve(modelDir), path.resolve(rootDir));
  if (DIR_LABELS[rel]) return DIR_LABELS[rel];
  for (const [known, label] of Object.entries(DIR_LABELS)) {
    if (rel === known || rel.endsWith(`/${known}`) || rel.endsWith(known)) {
      return label;
    }
  }
  return "custom";
}

export function resolveThemeModelDir(rootDir = resolveRepoRoot(), env = process.env) {
  const rawDir = String(env.THEME_MODEL_DIR || "").trim();
  const rawProfile = String(env.THEME_MODEL_PROFILE || "").trim().toLowerCase();
  const configuredExplicitly = Boolean(rawDir || rawProfile);

  let modelDir;
  if (rawDir) {
    modelDir = path.isAbsolute(rawDir) ? rawDir : path.join(rootDir, rawDir);
  } else if (rawProfile) {
    const mapped = PROFILE_DIRS[rawProfile];
    if (!mapped) {
      const known = Object.keys(PROFILE_DIRS).sort().join(", ");
      throw new Error(`THEME_MODEL_PROFILE inválido: ${rawProfile}. Use um de: ${known}.`);
    }
    modelDir = path.join(rootDir, mapped);
  } else {
    modelDir = path.join(rootDir, "dist");
  }

  modelDir = path.resolve(modelDir);
  return {
    rootDir: path.resolve(rootDir),
    modelDir,
    selected: labelForThemeDir(modelDir, rootDir),
    configuredExplicitly,
    allowsLegacyVectorizer:
      !configuredExplicitly && normalizeRel(modelDir, rootDir) === "dist",
  };
}

export function resolveThemeArtifactPaths(rootDir = resolveRepoRoot(), env = process.env) {
  const base = resolveThemeModelDir(rootDir, env);
  return {
    ...base,
    modelPath: path.join(base.modelDir, WEIGHTS),
    embedderPath: path.join(base.modelDir, EMBEDDER),
    legacyVectorizerPath: path.join(base.modelDir, LEGACY),
    classesPath: path.join(base.modelDir, CLASSES),
  };
}

export function validateThemeArtifacts(paths = resolveThemeArtifactPaths()) {
  if (!fs.existsSync(paths.modelPath)) {
    throw new Error(
      `Artefato temático ausente para '${paths.selected}': ${WEIGHTS}. ` +
        "Verifique THEME_MODEL_DIR / THEME_MODEL_PROFILE.",
    );
  }

  if (fs.existsSync(paths.embedderPath)) {
    return { ...paths, vectorizerPath: paths.embedderPath, ready: true };
  }

  if (paths.allowsLegacyVectorizer && fs.existsSync(paths.legacyVectorizerPath)) {
    return { ...paths, vectorizerPath: paths.legacyVectorizerPath, ready: true };
  }

  throw new Error(
    `Artefato temático ausente para '${paths.selected}': ${EMBEDDER}. ` +
      "Verifique THEME_MODEL_DIR / THEME_MODEL_PROFILE. " +
      "Não há fallback automático para o checkpoint v1.",
  );
}

export function readThemeClassesCompatibility(paths = resolveThemeArtifactPaths()) {
  if (!fs.existsSync(paths.classesPath)) return null;
  try {
    const raw = JSON.parse(fs.readFileSync(paths.classesPath, "utf8"));
    if (!Array.isArray(raw)) return false;
    const expected = [
      "autopercepcao",
      "vinculos",
      "desempenho",
      "fisico",
      "rupturas",
      "outros",
    ];
    return raw.length === 6 && expected.every((name, idx) => raw[idx] === name);
  } catch {
    return false;
  }
}

export function themePublicStatus(env = process.env) {
  const paths = resolveThemeArtifactPaths(resolveRepoRoot(), env);
  let ready = false;
  let error = null;
  try {
    validateThemeArtifacts(paths);
    ready = true;
  } catch (err) {
    error = err instanceof Error ? err.message : String(err);
  }
  const compatible = readThemeClassesCompatibility(paths);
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
      themeModel: fs.existsSync(paths.modelPath),
      themeEmbedder:
        fs.existsSync(paths.embedderPath) ||
        (paths.allowsLegacyVectorizer && fs.existsSync(paths.legacyVectorizerPath)),
    },
  };
}
