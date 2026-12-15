"use client";

import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  aggregateTemporalEntries,
  topCountKeys,
} from "./temporalAggregation";
import { getMacroMeta } from "./wheelMath";
import styles from "./impactbench.module.css";

function formatEntryWhen(raw) {
  const d = new Date(Number(raw) || raw);
  if (Number.isNaN(d.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "America/Sao_Paulo",
  }).format(d);
}

function counterToSeries(buckets, keys, field) {
  return buckets.map((bucket) => {
    const row = { key: bucket.key, label: bucket.label, entryCount: bucket.entryCount };
    for (const k of keys) {
      row[k] = bucket[field][k] || 0;
    }
    return row;
  });
}

const EMOTION_COLORS = [
  "#315C50",
  "#5B7C6E",
  "#8A9A5B",
  "#C4A35A",
  "#B07D62",
  "#6B7280",
  "#4A6FA5",
  "#7A5C8A",
];

const MACRO_COLORS = [
  "#1F4E45",
  "#3D6B5E",
  "#6B8F71",
  "#A3A377",
  "#C9A66B",
  "#8B6F5C",
  "#5E6C64",
  "#4F5D75",
];

export default function TemporalEvolutionPanel({
  entries = [],
  days,
  onOpenEntryInInsight,
}) {
  const [grain, setGrain] = useState("week");
  const [selectedKey, setSelectedKey] = useState(null);

  const aggregation = useMemo(
    () => aggregateTemporalEntries(entries, { grain, fillEmpty: true }),
    [entries, grain],
  );

  const emotionKeys = useMemo(
    () => topCountKeys(aggregation.totals.byEmotion, 6),
    [aggregation],
  );
  const macroKeys = useMemo(
    () => topCountKeys(aggregation.totals.byMacro, 6),
    [aggregation],
  );

  const countSeries = useMemo(
    () =>
      aggregation.buckets.map((b) => ({
        key: b.key,
        label: b.label,
        relatos: b.entryCount,
      })),
    [aggregation],
  );

  const emotionSeries = useMemo(
    () => counterToSeries(aggregation.buckets, emotionKeys, "emotions"),
    [aggregation, emotionKeys],
  );

  const macroSeries = useMemo(
    () => counterToSeries(aggregation.buckets, macroKeys, "macros"),
    [aggregation, macroKeys],
  );

  const selectedBucket =
    aggregation.buckets.find((b) => b.key === selectedKey) || null;

  const contributingEntries = useMemo(() => {
    if (!selectedBucket) return [];
    const idSet = new Set(selectedBucket.entryIds);
    return (entries || [])
      .filter((e) => idSet.has(String(e.id)))
      .sort((a, b) => Number(b.created_at) - Number(a.created_at));
  }, [entries, selectedBucket]);

  function selectBucketKey(key) {
    if (!key) return;
    setSelectedKey((prev) => (prev === key ? null : key));
  }

  function handleChartClick(state) {
    const key =
      state?.activePayload?.[0]?.payload?.key ||
      state?.activeLabel ||
      null;
    // activeLabel may be the display label; prefer payload.key
    const fromPayload = state?.activePayload?.[0]?.payload?.key;
    selectBucketKey(fromPayload || null);
  }

  function handleBarSegmentClick(data) {
    const key = data?.payload?.key || data?.key;
    selectBucketKey(key);
  }

  const periodLabel =
    days === "all" ? "histórico filtrado na API" : `janela de ${days} dias`;

  return (
    <section className={styles.secCard} aria-labelledby="temporal-evo-heading">
      <div className={styles.secCardHead}>
        <div>
          <span className={styles.provenanceTag}>EVOLUÇÃO TEMPORAL</span>
          <h2 id="temporal-evo-heading">Temas e emoções estimadas no tempo</h2>
        </div>
        <div className={styles.inlineFilterTabs}>
          {[
            { key: "week", label: "Semana" },
            { key: "month", label: "Mês" },
          ].map((tab) => (
            <button
              key={tab.key}
              type="button"
              className={grain === tab.key ? styles.tabActiveSmall : styles.tabSmall}
              onClick={() => {
                setGrain(tab.key);
                setSelectedKey(null);
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <p className={styles.mutedText} role="note">
        Contagens a partir das classificações já persistidas ({periodLabel};
        fuso {aggregation.timeZone}). São estimativas computacionais, não medições clínicas.
        Variações de frequência não implicam melhora, agravamento ou risco.
      </p>

      {aggregation.totals.entries === 0 ? (
        <p className={styles.mutedText}>Nenhum relato no período selecionado.</p>
      ) : (
        <>
          <div className={styles.temporalChartsGrid}>
            <article className={styles.temporalChartBlock} aria-labelledby="temporal-count-h">
              <header className={styles.temporalChartHead}>
                <h3 id="temporal-count-h">Quantidade de relatos</h3>
                <span className={styles.countPill}>{aggregation.totals.entries} no total</span>
              </header>
              <div className={styles.temporalChartPlot}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={countSeries}
                    margin={{ top: 8, right: 8, bottom: 4, left: -12 }}
                    onClick={handleChartClick}
                  >
                    <CartesianGrid stroke="rgba(38, 51, 47, 0.12)" vertical={false} />
                    <XAxis
                      dataKey="label"
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                      interval={0}
                      angle={-25}
                      textAnchor="end"
                      height={48}
                    />
                    <YAxis
                      allowDecimals={false}
                      width={28}
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                    />
                    <Tooltip
                      formatter={(value) => [`${value} relatos`, "Contagem"]}
                      labelFormatter={(label) => String(label)}
                    />
                    <Bar
                      dataKey="relatos"
                      name="Relatos"
                      fill="#315C50"
                      radius={[4, 4, 0, 0]}
                      isAnimationActive={false}
                      cursor="pointer"
                      onClick={handleBarSegmentClick}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </article>

            <article className={styles.temporalChartBlock} aria-labelledby="temporal-emo-h">
              <header className={styles.temporalChartHead}>
                <h3 id="temporal-emo-h">Frequência de emoções estimadas</h3>
                <span className={styles.countPill}>contagem absoluta</span>
              </header>
              <div className={styles.temporalChartPlot}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={emotionSeries}
                    margin={{ top: 8, right: 8, bottom: 4, left: -12 }}
                    onClick={handleChartClick}
                  >
                    <CartesianGrid stroke="rgba(38, 51, 47, 0.12)" vertical={false} />
                    <XAxis
                      dataKey="label"
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                      interval={0}
                      angle={-25}
                      textAnchor="end"
                      height={48}
                    />
                    <YAxis
                      allowDecimals={false}
                      width={28}
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                    />
                    <Tooltip />
                    {emotionKeys.map((key, idx) => (
                      <Bar
                        key={key}
                        dataKey={key}
                        stackId="emo"
                        fill={EMOTION_COLORS[idx % EMOTION_COLORS.length]}
                        isAnimationActive={false}
                        cursor="pointer"
                        onClick={handleBarSegmentClick}
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <ul className={styles.temporalLegend}>
                {emotionKeys.map((key, idx) => (
                  <li key={key}>
                    <span
                      className={styles.temporalSwatch}
                      style={{ background: EMOTION_COLORS[idx % EMOTION_COLORS.length] }}
                      aria-hidden="true"
                    />
                    {key}
                    <strong>{aggregation.totals.byEmotion[key] || 0}</strong>
                  </li>
                ))}
              </ul>
            </article>

            <article className={styles.temporalChartBlock} aria-labelledby="temporal-macro-h">
              <header className={styles.temporalChartHead}>
                <h3 id="temporal-macro-h">Frequência de macrotemas</h3>
                <span className={styles.countPill}>contagem absoluta</span>
              </header>
              <div className={styles.temporalChartPlot}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={macroSeries}
                    margin={{ top: 8, right: 8, bottom: 4, left: -12 }}
                    onClick={handleChartClick}
                  >
                    <CartesianGrid stroke="rgba(38, 51, 47, 0.12)" vertical={false} />
                    <XAxis
                      dataKey="label"
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                      interval={0}
                      angle={-25}
                      textAnchor="end"
                      height={48}
                    />
                    <YAxis
                      allowDecimals={false}
                      width={28}
                      tickLine={false}
                      axisLine={false}
                      tick={{ fill: "#5E6C64", fontSize: 11 }}
                    />
                    <Tooltip />
                    {macroKeys.map((key, idx) => (
                      <Bar
                        key={key}
                        dataKey={key}
                        stackId="macro"
                        fill={MACRO_COLORS[idx % MACRO_COLORS.length]}
                        isAnimationActive={false}
                        cursor="pointer"
                        onClick={handleBarSegmentClick}
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <ul className={styles.temporalLegend}>
                {macroKeys.map((key, idx) => (
                  <li key={key}>
                    <span
                      className={styles.temporalSwatch}
                      style={{ background: MACRO_COLORS[idx % MACRO_COLORS.length] }}
                      aria-hidden="true"
                    />
                    {getMacroMeta(key).label || key}
                    <strong>{aggregation.totals.byMacro[key] || 0}</strong>
                  </li>
                ))}
              </ul>
            </article>
          </div>

          <div className={styles.temporalPeriodTabs} role="group" aria-label="Períodos agregados">
            {aggregation.buckets.map((bucket) => (
              <button
                key={bucket.key}
                type="button"
                className={
                  selectedKey === bucket.key ? styles.tabActiveSmall : styles.tabSmall
                }
                aria-pressed={selectedKey === bucket.key}
                onClick={() => selectBucketKey(bucket.key)}
              >
                {bucket.label} ({bucket.entryCount})
              </button>
            ))}
          </div>

          <div className={styles.temporalBucketPanel} aria-live="polite">
            {!selectedBucket ? (
              <p className={styles.mutedText}>
                Selecione um período nos botões ou clique em uma barra do gráfico para listar os relatos.
              </p>
            ) : (
              <>
                <div className={styles.secCardHead}>
                  <div>
                    <span className={styles.provenanceTag}>PERÍODO SELECIONADO</span>
                    <h3 className={styles.temporalBucketTitle}>
                      {selectedBucket.label} · {selectedBucket.entryCount}{" "}
                      {selectedBucket.entryCount === 1 ? "relato" : "relatos"}
                    </h3>
                  </div>
                  <button
                    type="button"
                    className={styles.tabSmall}
                    onClick={() => setSelectedKey(null)}
                  >
                    Limpar
                  </button>
                </div>
                {selectedBucket.entryCount === 0 ? (
                  <p className={styles.mutedText}>
                    Nenhum relato neste intervalo (balde vazio entre períodos com dados).
                  </p>
                ) : (
                  <ol className={styles.timelineList}>
                    {contributingEntries.map((entry) => {
                      const macroLabel = getMacroMeta(entry.theme_macro).label;
                      return (
                        <li key={entry.id} className={styles.timelineItem}>
                          <div className={styles.timelineTop}>
                            <div className={styles.timelineTags}>
                              <span className={styles.macroPill}>{macroLabel}</span>
                              <span>
                                {entry.sub_emotion_symbol} {entry.primary_emotion || "sem classificação"}
                              </span>
                            </div>
                            <time>{formatEntryWhen(entry.created_at)}</time>
                          </div>
                          <p className={styles.timelineText}>
                            {entry.protected
                              ? `Trechos citados: ${entry.text || "Sem citação."}`
                              : entry.text}
                          </p>
                          {typeof onOpenEntryInInsight === "function" && (
                            <div className={styles.timelineSubs}>
                              <button
                                type="button"
                                onClick={() => onOpenEntryInInsight(entry)}
                              >
                                Abrir no DrillDown
                              </button>
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                )}
              </>
            )}
          </div>
        </>
      )}
    </section>
  );
}
