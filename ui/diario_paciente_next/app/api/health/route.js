import { getAuthDatabase } from "../auth/_database.js";
import { emotionPublicStatus } from "../../lib/emotionArtifacts.js";
import { emotionHeuristicPublicStatus } from "../../lib/emotionHeuristics.js";
import {
  isPythonWorkerWarm,
  warmupPythonWorker,
} from "../../lib/pythonRuntime.js";
import { themePublicStatus } from "../../lib/themeArtifacts.js";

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

  let themeInfo;
  try {
    themeInfo = themePublicStatus();
  } catch (error) {
    return Response.json(
      {
        ok: false,
        db: dbStatus,
        theme: {
          selected: "unknown",
          ready: false,
          error: error.message || "Falha ao resolver artefatos temáticos.",
        },
        error: error.message || "Falha ao resolver artefatos temáticos.",
      },
      { status: 503, headers: NO_STORE_HEADERS },
    );
  }

  let emotionInfo;
  try {
    emotionInfo = emotionPublicStatus();
  } catch (error) {
    return Response.json(
      {
        ok: false,
        db: dbStatus,
        theme: themeInfo.status,
        emotion: {
          selected: "unknown",
          ready: false,
          compatible: false,
          error: error.message || "Falha ao resolver artefatos emocionais.",
        },
        error: error.message || "Falha ao resolver artefatos emocionais.",
      },
      { status: 503, headers: NO_STORE_HEADERS },
    );
  }

  const warmup = new URL(request.url).searchParams.get("warmup") === "1";
  let workerWarm = isPythonWorkerWarm();
  let warmupError = null;
  let workerTheme = null;
  let workerEmotion = null;

  if (warmup) {
    try {
      // Falha explícita se a versão configurada (ex.: v2 / baseline-tfidf) não carregar.
      validateReadyOrThrow(themeInfo, "temáticos");
      validateReadyOrThrow(emotionInfo, "emocionais");
      const result = await warmupPythonWorker(90_000);
      workerWarm = Boolean(result?.warm ?? true);
      if (result?.theme && typeof result.theme === "object") {
        workerTheme = {
          selected: result.theme.selected,
          ready: Boolean(result.theme.ready),
          compatible: result.theme.compatible,
        };
      }
      if (result?.emotion && typeof result.emotion === "object") {
        workerEmotion = {
          selected: result.emotion.selected,
          ready: Boolean(result.emotion.ready),
          compatible: result.emotion.compatible,
        };
      }
    } catch (error) {
      workerWarm = false;
      warmupError = error.message || "Falha ao aquecer o worker Python.";
    }
  }

  const heuristicInfo = emotionHeuristicPublicStatus();
  const emotionStatus = workerEmotion || {
    selected: emotionInfo.status.selected,
    ready: emotionInfo.status.ready,
    compatible: emotionInfo.status.compatible,
  };
  // Prefer worker-reported heuristic profile when present (matches loaded predictor).
  if (workerEmotion?.heuristicProfile) {
    emotionStatus.heuristicProfile = workerEmotion.heuristicProfile;
    emotionStatus.heuristicRevisions = workerEmotion.heuristicRevisions || null;
  } else {
    emotionStatus.heuristicProfile = heuristicInfo.selected;
    emotionStatus.heuristicRevisions = {
      r1: heuristicInfo.r1,
      r3: heuristicInfo.r3,
      r4: heuristicInfo.r4,
    };
  }

  const body = {
    ok:
      !warmupError &&
      themeInfo.status.ready !== false &&
      emotionInfo.status.ready !== false &&
      heuristicInfo.ready !== false,
    db: dbStatus,
    artifacts: {
      ...themeInfo.artifacts,
      ...emotionInfo.artifacts,
    },
    theme: workerTheme || themeInfo.status,
    emotion: emotionStatus,
    heuristics: heuristicInfo,
    workerWarm,
  };
  if (warmupError) {
    body.ok = false;
    body.warmupError = warmupError;
  }

  return Response.json(body, {
    status: body.ok ? 200 : 503,
    headers: NO_STORE_HEADERS,
  });
}

function validateReadyOrThrow(info, kindLabel) {
  if (!info?.status?.ready) {
    throw new Error(
      info?.status?.error ||
        `Artefatos ${kindLabel} indisponíveis para '${info?.status?.selected || "desconhecido"}'.`,
    );
  }
}
