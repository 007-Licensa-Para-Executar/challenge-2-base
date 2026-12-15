/**
 * Agregação temporal de diários já persistidos (cliente).
 * Contrato:
 * - Fuso: America/Sao_Paulo (calendário civil do registro).
 * - Agrupamento: semana (segunda→domingo, chave = data da segunda) ou mês (YYYY-MM).
 * - Emoção: primary_emotion final; ausente/vazio → "sem_classificacao".
 * - Macrotema: theme_macro || agent1.macro_tema_validado; ausente → "sem_classificacao".
 * - Um relato conta 1 em emoção e 1 em macro (não multiplica).
 * - Períodos vazios: preenchidos entre o primeiro e o último balde com dados.
 * - Totais são contagens absolutas; proporção = count / entryCount do balde (0 se vazio).
 * - Não usa BM25 nem inventa tendência clínica.
 */

export const TEMPORAL_TIMEZONE = "America/Sao_Paulo";

const DAY_FMT = new Intl.DateTimeFormat("en-CA", {
  timeZone: TEMPORAL_TIMEZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function part(parts, type) {
  return parts.find((item) => item.type === type)?.value;
}

/** @returns {string|null} YYYY-MM-DD no fuso do contrato */
export function entryCalendarDay(createdAt, timeZone = TEMPORAL_TIMEZONE) {
  const ms = Number(createdAt);
  if (!Number.isFinite(ms)) return null;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return null;
  const fmt =
    timeZone === TEMPORAL_TIMEZONE
      ? DAY_FMT
      : new Intl.DateTimeFormat("en-CA", {
          timeZone,
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
        });
  const parts = fmt.formatToParts(d);
  const y = part(parts, "year");
  const m = part(parts, "month");
  const day = part(parts, "day");
  if (!y || !m || !day) return null;
  return `${y}-${m}-${day}`;
}

/** Segunda-feira civil da semana que contém dayISO (YYYY-MM-DD). */
export function mondayOfDay(dayISO) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayISO || ""));
  if (!match) return null;
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const utc = Date.UTC(y, m - 1, d);
  const dow = new Date(utc).getUTCDay();
  const offset = (dow + 6) % 7;
  const monday = new Date(utc - offset * 86400000);
  return monday.toISOString().slice(0, 10);
}

export function bucketKeyForDay(dayISO, grain) {
  if (!dayISO) return null;
  if (grain === "month") return dayISO.slice(0, 7);
  return mondayOfDay(dayISO);
}

export function normalizeEmotionKey(entry) {
  const raw = String(entry?.primary_emotion || "").trim().toLocaleLowerCase("pt-BR");
  return raw || "sem_classificacao";
}

export function normalizeMacroKey(entry) {
  const raw = String(
    entry?.theme_macro || entry?.agent1?.macro_tema_validado || "",
  )
    .trim()
    .toLocaleLowerCase("pt-BR");
  return raw || "sem_classificacao";
}

function labelForBucket(key, grain) {
  if (grain === "month") {
    const [y, m] = String(key).split("-");
    const monthNames = [
      "jan", "fev", "mar", "abr", "mai", "jun",
      "jul", "ago", "set", "out", "nov", "dez",
    ];
    const idx = Number(m) - 1;
    return `${monthNames[idx] || m}/${y}`;
  }
  const [y, m, d] = String(key).split("-");
  return `sem ${d}/${m}/${y}`;
}

function nextBucketKey(key, grain) {
  if (grain === "month") {
    const [y, m] = key.split("-").map(Number);
    const next = m === 12 ? { y: y + 1, m: 1 } : { y, m: m + 1 };
    return `${next.y}-${String(next.m).padStart(2, "0")}`;
  }
  const [y, m, d] = key.split("-").map(Number);
  const utc = Date.UTC(y, m - 1, d) + 7 * 86400000;
  return new Date(utc).toISOString().slice(0, 10);
}

function compareKeys(a, b) {
  return String(a).localeCompare(String(b));
}

/**
 * @param {object[]} entries
 * @param {{ grain?: "week"|"month", timeZone?: string, fillEmpty?: boolean }} [options]
 */
export function aggregateTemporalEntries(entries, options = {}) {
  const grain = options.grain === "month" ? "month" : "week";
  const timeZone = options.timeZone || TEMPORAL_TIMEZONE;
  const fillEmpty = options.fillEmpty !== false;
  const map = new Map();

  for (const entry of Array.isArray(entries) ? entries : []) {
    const day = entryCalendarDay(entry?.created_at, timeZone);
    const key = bucketKeyForDay(day, grain);
    if (!key) continue;
    let bucket = map.get(key);
    if (!bucket) {
      bucket = {
        key,
        label: labelForBucket(key, grain),
        entryCount: 0,
        emotions: Object.create(null),
        macros: Object.create(null),
        entryIds: [],
      };
      map.set(key, bucket);
    }
    const emotion = normalizeEmotionKey(entry);
    const macro = normalizeMacroKey(entry);
    bucket.entryCount += 1;
    bucket.emotions[emotion] = (bucket.emotions[emotion] || 0) + 1;
    bucket.macros[macro] = (bucket.macros[macro] || 0) + 1;
    bucket.entryIds.push(String(entry.id));
  }

  let keys = [...map.keys()].sort(compareKeys);
  if (fillEmpty && keys.length >= 2) {
    const filled = [];
    let cursor = keys[0];
    const end = keys[keys.length - 1];
    while (compareKeys(cursor, end) <= 0) {
      filled.push(cursor);
      if (cursor === end) break;
      cursor = nextBucketKey(cursor, grain);
    }
    keys = filled;
  }

  const buckets = keys.map((key) => {
    const existing = map.get(key);
    if (existing) return existing;
    return {
      key,
      label: labelForBucket(key, grain),
      entryCount: 0,
      emotions: Object.create(null),
      macros: Object.create(null),
      entryIds: [],
    };
  });

  const totals = {
    entries: 0,
    byEmotion: Object.create(null),
    byMacro: Object.create(null),
  };
  for (const bucket of buckets) {
    totals.entries += bucket.entryCount;
    for (const [k, v] of Object.entries(bucket.emotions)) {
      totals.byEmotion[k] = (totals.byEmotion[k] || 0) + v;
    }
    for (const [k, v] of Object.entries(bucket.macros)) {
      totals.byMacro[k] = (totals.byMacro[k] || 0) + v;
    }
  }

  return {
    grain,
    timeZone,
    buckets,
    totals,
    contract: {
      timeZone,
      grain,
      emotionField: "primary_emotion",
      macroField: "theme_macro|agent1.macro_tema_validado",
      emptyBuckets: fillEmpty,
      proportion: "count / entryCount do balde",
      clinicalInference: false,
    },
  };
}

export function bucketProportion(count, entryCount) {
  const n = Number(entryCount);
  if (!n) return 0;
  return Number(count || 0) / n;
}

/** Top N chaves por contagem (desc). */
export function topCountKeys(counter, limit = 6) {
  return Object.entries(counter || {})
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, limit)
    .map(([key]) => key);
}
