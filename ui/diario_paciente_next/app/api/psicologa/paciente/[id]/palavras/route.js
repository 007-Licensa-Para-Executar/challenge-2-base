import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { listarDiarios, obterPacientePorId } from "../../../../auth/_backend.js";
import { runDashboardCli } from "../../../../../lib/dashboardBridge.js";
import {
  getDemoPatientEntries,
  getDemoPatientSummary,
  isDemoPatientId,
} from "../../../../../lib/demoPatient.js";
import { requirePsicologaAuth } from "../../../_auth.js";

export const runtime = "nodejs";

const WORD_CLOUD_CACHE = Symbol.for("meu-diario.word-cloud-cache.v1");
const WORD_CLOUD_CACHE_LIMIT = 16;

function getWordCloudCache() {
  if (!globalThis[WORD_CLOUD_CACHE]) globalThis[WORD_CLOUD_CACHE] = new Map();
  return globalThis[WORD_CLOUD_CACHE];
}

function getWordCloudCacheKey(entries) {
  const source = entries.map((entry) => [entry.created_at, entry.text]);
  return createHash("sha256").update(JSON.stringify(source)).digest("hex");
}

function periodDaysToMs(value) {
  if (!value || value === "all") return null;
  const days = Number(value);
  return Number.isFinite(days) && days > 0 ? days * 86400000 : null;
}

export async function GET(request, context) {
  const denied = requirePsicologaAuth(request);
  if (denied) return denied;

  try {
    const { id } = await context.params;
    const demo = isDemoPatientId(id);
    const patient = demo ? getDemoPatientSummary(id) : obterPacientePorId(id);
    if (!patient) {
      return NextResponse.json({ message: "Paciente não encontrado." }, { status: 404 });
    }

    const entries = demo ? getDemoPatientEntries(id) : listarDiarios(id);
    const windowMs = periodDaysToMs(new URL(request.url).searchParams.get("days"));
    const now = Date.now();
    const currentEntries = windowMs === null
      ? entries
      : entries.filter((entry) => {
          const createdAt = Number(entry.created_at);
          return createdAt >= now - windowMs && createdAt <= now;
        });

    const cache = getWordCloudCache();
    const cacheKey = getWordCloudCacheKey(currentEntries);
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

    return NextResponse.json(
      {
        wordCloud: {
          entryCount: wordCloud.entryCount,
          words: wordCloud.words,
        },
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    console.error("Erro em GET /api/psicologa/paciente/[id]/palavras:", error);
    return NextResponse.json(
      { message: "Não foi possível extrair palavras-chave dos relatos." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
