import { createHash } from "node:crypto";
import { listarDiarios, obterPacientePorId } from "../../../../auth/_backend.js";
import { runDashboardCli, runOrchestratorCli } from "../../../../../lib/dashboardBridge.js";
import {
  DEMO_PATIENT_ID,
  getDemoPatientEntries,
  getDemoPatientSummary,
  isDemoPatientId,
} from "../../../../../lib/demoPatient.js";
import { integrationEnabled, integrationPatient, localDemo } from "../../../../../lib/integrationDemo.js";
import { listProtectedDiaries } from "../../../../../lib/patientDiary.js";
import { protectedAnalysisToDashboard } from "../../../../../lib/domain/protectedWheelData.js";
import { requirePsicologaAuth } from "../../../_auth.js";

export const runtime = "nodejs";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };
const WORD_CLOUD_CACHE = Symbol.for("meu-diario.word-cloud-cache.v1");
const WORD_CLOUD_CACHE_LIMIT = 16;

function getWordCloudCache() {
  if (!globalThis[WORD_CLOUD_CACHE]) globalThis[WORD_CLOUD_CACHE] = new Map();
  return globalThis[WORD_CLOUD_CACHE];
}

function getWordCloudCacheKey(patientId, entries) {
  const source = entries.map((entry) => [entry.created_at, entry.text]);
  return createHash("sha256").update(JSON.stringify([patientId, source])).digest("hex");
}

function periodDaysToMs(value) {
  if (!value || value === "all") return null;
  const days = Number(value);
  return Number.isFinite(days) && days > 0 ? days * 86400000 : null;
}

export async function GET(request, context) {
  const { id: patientId } = await context.params;
  const denied = await requirePsicologaAuth(request, { patientId });
  if (denied) return denied;

  try {
    const { id } = await context.params;
    const days = new URL(request.url).searchParams.get("days") || "all";
    if (id === DEMO_PATIENT_ID && !["all", "7", "14", "30"].includes(days)) {
      return Response.json({ message: "Período inválido." }, { status: 400, headers: NO_STORE_HEADERS });
    }
    const windowMs = periodDaysToMs(days);
    const now = Date.now();
    let entries;
    if (integrationEnabled()) {
      if (!localDemo(request)) {
        return Response.json({ message: "Paciente fora da demonstração." }, { status: 403, headers: NO_STORE_HEADERS });
      }
      if (id === DEMO_PATIENT_ID) {
        const demoEntries = getDemoPatientEntries()
          .filter((entry) => {
            const createdAt = Number(entry.created_at);
            return windowMs === null || (createdAt >= now - windowMs && createdAt <= now);
          })
          .map((entry) => ({
            id: entry.id,
            recorded_at: new Date(Number(entry.created_at)).toISOString(),
          }));
        const payload = await runOrchestratorCli("list", {
          patient_key: "patient_clara",
          entries: demoEntries,
        });
        entries = protectedAnalysisToDashboard(payload, {
          patientId: id,
          days,
          valence: "all",
        }).entries;
      } else if (integrationPatient(id)) {
        entries = await listProtectedDiaries(id, id);
      } else {
        return Response.json({ message: "Paciente fora da demonstração." }, { status: 403, headers: NO_STORE_HEADERS });
      }
    } else {
      const demo = isDemoPatientId(id);
      const patient = demo ? getDemoPatientSummary(id) : obterPacientePorId(id);
      if (!patient) {
        return Response.json({ message: "Paciente não encontrado." }, { status: 404 });
      }
      entries = demo ? getDemoPatientEntries(id) : listarDiarios(id);
    }
    const currentEntries = windowMs === null
      ? entries
      : entries.filter((entry) => {
          const createdAt = Number(entry.created_at);
          return createdAt >= now - windowMs && createdAt <= now;
        });

    const cache = getWordCloudCache();
    const cacheKey = getWordCloudCacheKey(id, currentEntries);
    let wordCloudPromise = cache.get(cacheKey);
    if (wordCloudPromise) {
      cache.delete(cacheKey);
      cache.set(cacheKey, wordCloudPromise);
    } else {
      wordCloudPromise = runDashboardCli(
        "word-cloud",
        { entries: currentEntries.map((entry) => ({ text: entry.text })) },
        120000,
      );
      cache.set(cacheKey, wordCloudPromise);
      while (cache.size > WORD_CLOUD_CACHE_LIMIT) {
        cache.delete(cache.keys().next().value);
      }
    }

    let wordCloud;
    try {
      wordCloud = await wordCloudPromise;
    } catch (error) {
      cache.delete(cacheKey);
      throw error;
    }

    return Response.json(
      {
        wordCloud: {
          entryCount: wordCloud.entryCount,
          words: wordCloud.words,
        },
      },
      { headers: NO_STORE_HEADERS },
    );
  } catch (error) {
    if (integrationEnabled()) {
      return Response.json({ message: "Histórico protegido indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
    }
    console.error("Erro em GET /api/psicologa/paciente/[id]/palavras:", error);
    return Response.json(
      { message: "Não foi possível extrair palavras-chave dos relatos." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
