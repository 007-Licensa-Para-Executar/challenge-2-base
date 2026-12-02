import fs from "node:fs";
import path from "node:path";
import { getAuthDatabase } from "../auth/_database.js";
import {
  isPythonWorkerWarm,
  resolveRepoRoot,
  warmupPythonWorker,
} from "../../lib/pythonRuntime.js";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };

export async function GET(request) {
  let dbStatus = "ok";
  try {
    getAuthDatabase().prepare("SELECT 1 AS ok").get();
  } catch (error) {
    dbStatus = "error";
    return Response.json(
      {
        ok: false,
        db: dbStatus,
        error: error.message || "Falha ao acessar o banco SQLite.",
      },
      { status: 503, headers: NO_STORE_HEADERS },
    );
  }

  const distDir = path.join(resolveRepoRoot(), "dist");
  const artifacts = {
    emotionModel: fs.existsSync(path.join(distDir, "emotion_classifier.joblib")),
    themeModel: fs.existsSync(path.join(distDir, "best_theme_mlp.pt")),
    themeEmbedder:
      fs.existsSync(path.join(distDir, "theme_embedder.joblib")) ||
      fs.existsSync(path.join(distDir, "tfidf_vectorizer.joblib")),
  };

  const warmup = new URL(request.url).searchParams.get("warmup") === "1";
  let workerWarm = isPythonWorkerWarm();
  let warmupError = null;

  if (warmup) {
    try {
      const result = await warmupPythonWorker(90_000);
      workerWarm = Boolean(result?.warm ?? true);
    } catch (error) {
      workerWarm = false;
      warmupError = error.message || "Falha ao aquecer o worker Python.";
    }
  }

  const body = {
    ok: true,
    db: dbStatus,
    artifacts,
    workerWarm,
  };
  if (warmupError) {
    body.warmupError = warmupError;
  }

  return Response.json(body, { status: 200, headers: NO_STORE_HEADERS });
}
