import { ChevronDown, ExternalLink } from "lucide-react";
import type {
  StrategyLabSnapshot,
  StrategyRecord,
  WindowStats,
} from "../api/types.gen";
import { i18n, type Key, useI18n } from "../i18n";

const STATUS: Record<
  StrategyRecord["status"],
  { key: Key; className: string }
> = {
  active: { key: "strategyActive", className: "border-up/40 bg-up/10 text-up" },
  trial: {
    key: "strategyTrial",
    className: "border-warn/40 bg-warn/10 text-fg",
  },
  demoted: { key: "strategyDemoted", className: "border-line text-muted" },
};

const STYLE: Record<StrategyRecord["info"]["style"], Key> = {
  trend: "styleTrend",
  breakout: "styleBreakout",
  momentum: "styleMomentum",
  mean_reversion: "styleMeanReversion",
};

function percent(value: number | null, signed: boolean): string {
  if (value === null) return "-";
  const text = (value * 100).toFixed(1);
  return signed && value > 0 ? `+${text}%` : `${text}%`;
}

function tone(value: number | null): string {
  if (value === null || value === 0) return "text-muted";
  return value > 0 ? "text-up" : "text-down";
}

/** One window's numbers: return against holding the pool, drawdown, hit rate. */
function Window({
  label,
  stats,
  dim,
}: {
  label: string;
  stats: WindowStats;
  dim: boolean;
}) {
  const { t } = useI18n();
  return (
    <div
      className={`flex flex-col gap-1 rounded-xl border border-line-soft bg-surface-2/50 px-3 py-2 ${dim ? "opacity-60" : ""}`}
    >
      <span className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted">
        <span className="font-semibold text-fg">{label}</span>
        {stats.days > 0 ? (
          <span>{t("sessionsCount", { n: stats.days })}</span>
        ) : (
          <span>{t("noSessionsYet")}</span>
        )}
      </span>
      {stats.days > 0 && (
        <span className="num flex flex-wrap gap-x-3 text-xs text-muted">
          <span>
            {t("strategyReturn")}{" "}
            <span className={tone(stats.total_return)}>
              {percent(stats.total_return, true)}
            </span>
          </span>
          <span>
            {t("vsPool")} {percent(stats.pool_return, true)}
          </span>
          <span>
            {t("maxDrawdownLabel")} {percent(stats.max_drawdown, false)}
          </span>
          <span>
            {t("avgExposure")} {percent(stats.avg_exposure, false)}
          </span>
          <span>
            {t("beatSpy")}{" "}
            {stats.hit_rate === null ? "-" : percent(stats.hit_rate, false)} (
            {t("entriesOf", { hits: stats.hits, n: stats.matured })})
          </span>
        </span>
      )}
    </div>
  );
}

function Row({ record }: { record: StrategyRecord }) {
  const { t } = useI18n();
  const { info } = record;
  const status = STATUS[record.status];
  return (
    <li>
      <details className="group">
        <summary className="flex min-h-11 cursor-pointer list-none flex-col gap-2 rounded-xl px-3 py-2.5 hover:bg-surface-2/60 [&::-webkit-details-marker]:hidden">
          <span className="flex flex-wrap items-center gap-2">
            <span className="num w-7 shrink-0 text-sm font-semibold text-muted">
              #{record.rank}
            </span>
            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-fg">
              {info.name}
            </span>
            <span className="rounded-full border border-line-soft px-2 py-0.5 text-xs text-muted">
              {t(STYLE[info.style])}
            </span>
            <span
              data-status={record.status}
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${status.className}`}
            >
              {t(status.key)}
            </span>
            <ChevronDown
              size={16}
              aria-hidden="true"
              className="text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
            />
          </span>
          <span className="grid gap-2 sm:grid-cols-2">
            <Window
              label={t("liveShadow")}
              stats={record.live}
              dim={record.ranked_on !== "live"}
            />
            <Window
              label={
                record.ranked_on === "live"
                  ? t("backtestOnly")
                  : `${t("backtestOnly")} · ${t("rankedOnBacktest")}`
              }
              stats={record.backtest}
              dim={record.ranked_on === "live"}
            />
          </span>
        </summary>
        <div className="mt-1 mb-3 flex flex-col gap-1.5 pl-3 text-xs text-muted sm:pl-10">
          <p className="text-fg">{info.summary}</p>
          <p>
            {t("strategySource")}:{" "}
            <a
              href={info.source.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-accent-strong underline-offset-2 hover:underline"
            >
              {info.source.title} · {info.source.author}
              <ExternalLink size={12} aria-hidden="true" />
            </a>
          </p>
          <p>
            {t("strategyDiffers")}: {info.differs}
          </p>
          <p className="num">{t("sinceDay", { day: info.live_since })}</p>
        </div>
      </details>
    </li>
  );
}

/** The library's ranking: active first, then trial, then demoted. */
export function StrategyLibrarySection({
  snapshot,
}: {
  snapshot: StrategyLabSnapshot | null;
}) {
  const { t } = useI18n();
  return (
    <section
      aria-label={t("strategyLibrary")}
      className="rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5"
    >
      <h2 className="text-base font-semibold text-fg">
        {t("strategyLibrary")}
      </h2>
      {snapshot === null ? (
        <p className="mt-3 text-sm text-muted">{t("noStrategies")}</p>
      ) : (
        <>
          <p className="mt-1 max-w-3xl text-xs text-muted">
            {t("strategyLibraryHelp", { bps: snapshot.cost_bps })}
          </p>
          <ul className="mt-3 divide-y divide-line-soft">
            {snapshot.strategies.map((record) => (
              <Row key={record.info.id} record={record} />
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted">
            {t("computedAt", {
              time: new Date(snapshot.computed_at).toLocaleString(i18n.locale),
            })}
          </p>
          {snapshot.skipped_symbols.length > 0 && (
            <p className="text-xs text-muted">
              {t("skippedSymbols", {
                symbols: snapshot.skipped_symbols.join(", "),
              })}
            </p>
          )}
        </>
      )}
    </section>
  );
}
