import { ChevronDown } from "lucide-react";
import { useState } from "react";
import type { CallOutcome, HorizonStats, TrackRecord } from "../api/types.gen";
import { i18n, type Key, useI18n } from "../i18n";
import { Person } from "../people/Person";
import { tally, type Verdict, verdictOf } from "./verdict";

const DEFAULT_HORIZON = 5;
const TICKS = [0, 25, 50, 75, 100];
const ROW_GRID =
  "sm:grid-cols-[minmax(0,13rem)_minmax(0,1fr)_minmax(0,12rem)] sm:gap-x-5";

function percent(value: number, digits: number, signed: boolean): string {
  const text = (value * 100).toFixed(digits);
  return signed && value > 0 ? `+${text}%` : `${text}%`;
}

function pick(outcome: CallOutcome, index: number): number | null {
  return outcome.relative[index] ?? outcome.returns[index] ?? null;
}

function tone(signal: number, value: number | null): string {
  if (value === null || signal === 0) return "text-muted";
  return Math.sign(signal) === Math.sign(value) ? "text-up" : "text-down";
}

const VERDICT: Record<Verdict, { key: Key; className: string }> = {
  better: {
    key: "verdictBetter",
    className: "border-up/40 bg-up/10 text-up",
  },
  worse: {
    key: "verdictWorse",
    className: "border-down/40 bg-down/10 text-down",
  },
  unclear: { key: "verdictUnclear", className: "border-line text-muted" },
};

/** Too few samples never earns a verdict, whatever the interval says. */
function rowVerdict(stats: HorizonStats | undefined): Verdict {
  if (!stats?.enough) return "unclear";
  return verdictOf(stats.hit_low, stats.hit_high);
}

function Outcome({ outcome, index }: { outcome: CallOutcome; index: number }) {
  const { t } = useI18n();
  const value = pick(outcome, index);
  const right =
    value === null || outcome.signal === 0
      ? null
      : Math.sign(outcome.signal) === Math.sign(value);
  const verdict =
    right === null
      ? null
      : right
        ? ("callRight" as const)
        : ("callWrong" as const);
  const text = value === null ? "" : percent(value, 1, true);
  return (
    <li className="num flex flex-wrap items-baseline gap-x-3 text-xs text-muted">
      <span>{outcome.entry_day}</span>
      <span>{outcome.label}</span>
      <span>{outcome.signal}</span>
      {value === null ? (
        <span className="text-muted">
          {t(
            outcome.status?.[index] === "missing"
              ? "missingData"
              : "notMatured",
          )}
        </span>
      ) : (
        <span
          className={tone(outcome.signal, value)}
          role="img"
          title={verdict ? t(verdict) : undefined}
          aria-label={verdict ? `${t(verdict)} ${text}` : text}
        >
          {text}
          {verdict && (
            <span aria-hidden="true">
              {" "}
              {verdict === "callRight" ? "✓" : "✗"}
            </span>
          )}
        </span>
      )}
    </li>
  );
}

function Metrics({
  stats,
  dim,
}: {
  stats: HorizonStats | undefined;
  dim: boolean;
}) {
  const { t } = useI18n();
  if (!stats) return null;
  return (
    <span
      className={`num flex flex-wrap gap-x-3 text-xs text-muted ${dim ? "opacity-50" : ""}`}
    >
      <span>
        {t("hitRate")}{" "}
        {stats.hit_rate === null ? "-" : percent(stats.hit_rate, 0, false)}
        {stats.hit_rate !== null &&
          stats.hit_low != null &&
          stats.hit_high != null &&
          t("hitInterval", {
            low: percent(stats.hit_low, 0, false),
            high: percent(stats.hit_high, 0, false),
          })}
      </span>
      <span>
        {t("bullMinusBear")}{" "}
        {stats.spread === null ? "-" : percent(stats.spread, 1, true)}
      </span>
      <span>
        {t("icLabel")} {stats.ic === null ? "-" : stats.ic.toFixed(2)}
      </span>
    </span>
  );
}

/** The 0 to 100% scale: dashed coin-flip line, likely range bar, hit-rate dot. */
function RangeBar({
  stats,
  dim,
}: {
  stats: HorizonStats | undefined;
  dim: boolean;
}) {
  const { t } = useI18n();
  const hit = stats?.hit_rate ?? null;
  const low = stats?.hit_low ?? null;
  const high = stats?.hit_high ?? null;
  const label =
    hit === null
      ? t("trackChartNoRange", { hit: "-" })
      : low !== null && high !== null
        ? t("trackChart", {
            hit: percent(hit, 0, false),
            low: percent(low, 0, false),
            high: percent(high, 0, false),
          })
        : t("trackChartNoRange", { hit: percent(hit, 0, false) });
  return (
    <span
      role="img"
      aria-label={label}
      className={`relative block h-7 w-full ${dim ? "opacity-50" : ""}`}
    >
      <span className="absolute inset-x-0 top-[13px] h-0.5 rounded bg-surface-3" />
      <span className="absolute inset-y-0 left-1/2 border-l border-dashed border-muted" />
      {low !== null && high !== null && (
        <span
          data-part="range"
          className="absolute top-[9px] h-2.5 rounded-full bg-accent/35"
          style={{ left: `${low * 100}%`, width: `${(high - low) * 100}%` }}
        />
      )}
      {hit !== null && (
        <span
          data-part="dot"
          className="absolute top-[6px] h-4 w-4 rounded-full bg-accent ring-2 ring-surface"
          style={{ left: `calc(${hit * 100}% - ${hit * 16}px)` }}
        />
      )}
    </span>
  );
}

function Kpi({
  label,
  value,
  note,
}: {
  label: string;
  value: number;
  note: string;
}) {
  return (
    <div className="flex flex-col gap-1 rounded-2xl border border-line-soft bg-surface-2/50 px-4 py-3">
      <span className="text-xs text-muted">{label}</span>
      <span className="num text-2xl font-semibold text-fg">{value}</span>
      <span className="text-xs text-muted">{note}</span>
    </div>
  );
}

/** Each role's scored calls against a coin flip, per horizon, with the
 * numbers behind it and every call underneath. */
export function TrackRecordSection({
  record,
  names,
}: {
  record: TrackRecord | null;
  names: Record<string, string>;
}) {
  const { t, word } = useI18n();
  const [chosen, setChosen] = useState(DEFAULT_HORIZON);
  const horizon =
    record && !record.horizons.includes(chosen)
      ? (record.horizons[0] ?? chosen)
      : chosen;
  const index = record ? record.horizons.indexOf(horizon) : -1;
  const counts = record && index >= 0 ? tally(record, index) : null;
  return (
    <section
      aria-label={t("trackRecord")}
      className="rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5"
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="min-w-0 flex-1 text-base font-semibold text-fg">
          {record ? t("trackTitle", { n: horizon }) : t("trackRecord")}
        </h2>
        {record && (
          <div className="flex gap-1 rounded-xl border border-line-soft bg-surface-2/50 p-1">
            {record.horizons.map((days) => (
              <button
                key={days}
                type="button"
                aria-pressed={days === horizon}
                onClick={() => setChosen(days)}
                className={`min-h-11 min-w-11 rounded-lg px-3 text-sm transition-colors ${
                  days === horizon
                    ? "bg-accent/15 font-semibold text-accent-strong"
                    : "text-muted hover:bg-surface-2 hover:text-fg"
                }`}
              >
                {t("horizonDays", { n: days })}
              </button>
            ))}
          </div>
        )}
      </div>
      {record === null ? (
        <p className="mt-3 text-sm text-muted">{t("noTrackRecord")}</p>
      ) : (
        <>
          {counts && (
            <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Kpi
                label={t("kpiScored")}
                value={counts.scored}
                note={t("kpiScoredNote", { n: record.roles.length })}
              />
              <Kpi
                label={t("verdictBetter")}
                value={counts.better}
                note={t("kpiBetterNote")}
              />
              <Kpi
                label={t("kpiPending")}
                value={counts.pending}
                note={t("kpiPendingNote")}
              />
              <Kpi
                label={t("kpiMissing")}
                value={counts.missing}
                note={t("kpiMissingNote")}
              />
            </div>
          )}
          <ul className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">
            <li className="flex items-center gap-1.5">
              <span className="h-3 w-3 rounded-full bg-accent" />
              {t("trackLegendDot")}
            </li>
            <li className="flex items-center gap-1.5">
              <span className="h-2 w-5 rounded-full bg-accent/35" />
              {t("trackLegendBar")}
            </li>
            <li className="flex items-center gap-1.5">
              <span className="h-3 border-l border-dashed border-muted" />
              {t("trackLegendCoin")}
            </li>
          </ul>
          <div
            aria-hidden="true"
            className={`mt-3 hidden px-3 sm:grid ${ROW_GRID}`}
          >
            <span />
            <span className="num relative block h-4 text-[11px] text-muted">
              {TICKS.map((tick) => (
                <span
                  key={tick}
                  className="absolute whitespace-nowrap"
                  style={{
                    left: `${tick}%`,
                    transform:
                      tick === 0
                        ? undefined
                        : tick === 100
                          ? "translateX(-100%)"
                          : "translateX(-50%)",
                  }}
                >
                  {tick === 50 ? `${tick}% ${t("coinFlip")}` : `${tick}%`}
                </span>
              ))}
            </span>
            <span />
          </div>
          <ul className="mt-1 divide-y divide-line-soft">
            {record.roles.map((role) => {
              const stats = role.horizons.find(
                (h) => h.horizon_days === horizon,
              );
              const dim = stats?.enough === false;
              const verdict = rowVerdict(stats);
              return (
                <li key={role.role_id}>
                  <details className="group">
                    <summary
                      className={`grid min-h-11 cursor-pointer list-none items-center gap-y-2 rounded-xl px-3 py-2.5 hover:bg-surface-2/60 [&::-webkit-details-marker]:hidden ${ROW_GRID}`}
                    >
                      <span className="flex min-w-0 items-center gap-3">
                        <span className="-my-1 shrink-0">
                          <Person roleId={role.role_id} size="sm" />
                        </span>
                        <span className="flex min-w-0 flex-col">
                          <span className="truncate text-sm font-semibold text-fg">
                            {word(role.role_id, names[role.role_id])}
                          </span>
                          <span className="text-xs text-muted">
                            {t("callsCount", { n: role.calls })}
                          </span>
                        </span>
                      </span>
                      <RangeBar stats={stats} dim={dim} />
                      <span className="flex flex-wrap items-center gap-2 sm:justify-end">
                        <span
                          data-verdict={verdict}
                          className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${VERDICT[verdict].className}`}
                        >
                          {t(VERDICT[verdict].key)}
                        </span>
                        {dim && (
                          <span className="rounded-full border border-warn/40 bg-warn/10 px-2 py-0.5 text-xs text-fg">
                            {t("tooFewSamples")}
                          </span>
                        )}
                        <ChevronDown
                          size={16}
                          aria-hidden="true"
                          className="text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
                        />
                      </span>
                      <span className="sm:col-span-3">
                        <Metrics stats={stats} dim={dim} />
                      </span>
                    </summary>
                    <ul className="mt-1 mb-3 space-y-2 pl-3 sm:pl-16">
                      {role.symbols.map((symbol) => {
                        const symbolStats = symbol.horizons.find(
                          (h) => h.horizon_days === horizon,
                        );
                        return (
                          <li key={symbol.symbol}>
                            <details className="rounded-lg bg-surface-2/40 px-3 py-1.5">
                              <summary className="flex min-h-11 cursor-pointer flex-col justify-center gap-0.5 text-xs text-fg">
                                <span>
                                  <span className="rounded bg-accent/15 px-1.5 py-0.5 font-mono font-semibold text-accent-strong">
                                    {symbol.symbol}
                                  </span>{" "}
                                  <span className="text-muted">
                                    {t("callsCount", { n: symbol.calls })}
                                  </span>
                                  {symbolStats?.enough === false && (
                                    <span className="ml-2 rounded-full border border-warn/40 bg-warn/10 px-2 py-0.5 text-xs text-fg">
                                      {t("tooFewSamples")}
                                    </span>
                                  )}
                                </span>
                                <Metrics
                                  stats={symbolStats}
                                  dim={symbolStats?.enough === false}
                                />
                              </summary>
                              <ul className="mt-1 mb-1 space-y-1 pl-1">
                                {symbol.outcomes.map((outcome) => (
                                  <Outcome
                                    key={`${outcome.meeting_id}-${outcome.entry_day}`}
                                    outcome={outcome}
                                    index={index}
                                  />
                                ))}
                              </ul>
                            </details>
                          </li>
                        );
                      })}
                    </ul>
                  </details>
                </li>
              );
            })}
          </ul>
          <p className="mt-3 text-xs text-muted">
            {t("computedAt", {
              time: new Date(record.computed_at).toLocaleString(i18n.locale),
            })}
            {" · "}
            {t("trackRecordHelp")}
          </p>
          {record.first_entry_day && record.last_entry_day && (
            <p className="text-xs text-muted">
              {t("period", {
                from: record.first_entry_day,
                to: record.last_entry_day,
              })}
            </p>
          )}
        </>
      )}
    </section>
  );
}
