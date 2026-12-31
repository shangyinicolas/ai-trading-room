import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CostsOut } from "../api/types.gen";
import { type Key, useI18n } from "../i18n";

export type CostWindow = CostsOut["window"];

const WINDOWS: { id: CostWindow; key: Key }[] = [
  { id: "today", key: "costToday" },
  { id: "week", key: "costWeek" },
  { id: "month", key: "costMonth" },
  { id: "all", key: "costAll" },
];

const PROVIDER_BAR: Record<string, string> = {
  anthropic: "bg-accent",
  deepseek: "bg-up",
  openai: "bg-warn",
  gemini: "bg-fg/60",
};

/** Dollars with enough places that a cheap model does not read as $0.00. */
export function usd(value: string | number): string {
  const n = Number(value);
  if (n === 0) return "$0";
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  return `$${n.toFixed(4)}`;
}

export function tokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return String(n);
}

function Budget({
  label,
  spent,
  cap,
}: {
  label: string;
  spent: string;
  cap: string | null;
}) {
  const share = cap ? Math.min(Number(spent) / Number(cap), 1) : null;
  return (
    <div className="flex min-w-40 flex-1 flex-col gap-1 rounded-xl border border-line-soft bg-surface-2/50 px-3 py-2">
      <span className="flex items-baseline justify-between gap-2 text-xs text-muted">
        <span>{label}</span>
        <span className="num text-fg">
          {usd(spent)}
          {cap && <span className="text-muted"> / {usd(cap)}</span>}
        </span>
      </span>
      {share !== null && (
        <span className="h-1.5 overflow-hidden rounded-full bg-line-soft">
          <span
            className={`block h-full rounded-full ${share >= 0.9 ? "bg-down" : "bg-accent"}`}
            style={{ width: `${share * 100}%` }}
          />
        </span>
      )}
    </div>
  );
}

/** Spending split by model, then each role's cost per meeting on each model it
 * has used, so a seat moved to another model can be compared like for like. */
export function CostBreakdown({
  load = api.costs,
}: {
  load?: (window: CostWindow) => Promise<CostsOut>;
}) {
  const { t } = useI18n();
  const [window, setWindow] = useState<CostWindow>("week");
  const [data, setData] = useState<CostsOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    load(window).then(
      (out) => live && setData(out),
      (e: unknown) =>
        live && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      live = false;
    };
  }, [window, load]);

  const total = data ? Number(data.total_usd) : 0;
  return (
    <section
      id="costs"
      aria-label={t("costByModel")}
      className="rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5"
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="flex-1 text-base font-semibold text-fg">
          {t("costByModel")}
        </h2>
        <fieldset
          aria-label={t("costWindow")}
          className="flex rounded-full border border-line-soft bg-surface-2/60 p-0.5"
        >
          {WINDOWS.map((w) => (
            <button
              key={w.id}
              type="button"
              aria-pressed={w.id === window}
              onClick={() => setWindow(w.id)}
              className={`min-h-9 rounded-full px-3 text-xs transition-colors ${
                w.id === window
                  ? "bg-accent/15 font-semibold text-accent"
                  : "text-muted hover:text-fg"
              }`}
            >
              {t(w.key)}
            </button>
          ))}
        </fieldset>
      </div>
      <p className="mt-1 max-w-3xl text-xs text-muted">
        {t("costByModelHelp")}
      </p>
      {error && <p className="mt-3 text-sm text-down">{error}</p>}
      {data && (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <Budget
              label={t("costTodayBudget")}
              spent={data.today_usd}
              cap={data.daily_budget_usd}
            />
            <Budget
              label={t("costMonthBudget")}
              spent={data.month_usd}
              cap={data.monthly_budget_usd}
            />
          </div>
          <p className="num mt-3 text-sm text-fg">
            {t("costTotal")}{" "}
            <span className="font-semibold">{usd(data.total_usd)}</span>
            <span className="text-muted">
              {" "}
              · {t("meetingsCount", { n: data.meetings })}
            </span>
          </p>
          {data.models.length === 0 ? (
            <p className="mt-3 text-sm text-muted">{t("noCosts")}</p>
          ) : (
            <>
              <ul className="mt-2 flex flex-col gap-2.5">
                {data.models.map((m) => {
                  const share = total > 0 ? Number(m.cost_usd) / total : 0;
                  return (
                    <li key={m.model} className="flex flex-col gap-1">
                      <span className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm">
                        <span className="font-mono font-semibold text-fg">
                          {m.model}
                        </span>
                        {m.provider && (
                          <span className="text-xs text-muted">
                            {m.provider}
                          </span>
                        )}
                        <span className="num ml-auto font-semibold text-fg">
                          {usd(m.cost_usd)}
                          <span className="ml-1 text-xs font-normal text-muted">
                            {(share * 100).toFixed(0)}%
                          </span>
                        </span>
                      </span>
                      <span className="h-2 overflow-hidden rounded-full bg-line-soft">
                        <span
                          className={`block h-full rounded-full ${PROVIDER_BAR[m.provider ?? ""] ?? "bg-muted"}`}
                          style={{ width: `${Math.max(share * 100, 1)}%` }}
                        />
                      </span>
                      <span className="num flex flex-wrap gap-x-3 text-xs text-muted">
                        <span>
                          {t("perMeeting", { usd: usd(m.per_meeting_usd) })}
                        </span>
                        <span>{t("meetingsCount", { n: m.meetings })}</span>
                        <span>{t("llmCallsCount", { n: m.calls })}</span>
                        <span>
                          {t("tokensInOut", {
                            input: tokens(m.input_tokens),
                            output: tokens(m.output_tokens),
                          })}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ul>
              <h3 className="mt-5 text-sm font-semibold text-fg">
                {t("costByRole")}
              </h3>
              <p className="mt-0.5 text-xs text-muted">{t("costByRoleHelp")}</p>
              <ul className="mt-2 divide-y divide-line-soft">
                {data.roles.map((role) => (
                  <li
                    key={role.role_id}
                    className="flex flex-col gap-1.5 py-2 sm:flex-row sm:items-center sm:gap-3"
                  >
                    <span className="flex items-baseline gap-2 sm:w-56 sm:shrink-0">
                      <span className="text-sm text-fg">
                        {role.display_name}
                      </span>
                      <span className="num text-xs text-muted">
                        {usd(role.cost_usd)}
                      </span>
                    </span>
                    <span className="flex flex-wrap gap-1.5">
                      {role.models.map((m) => {
                        const current = m.model === role.current_model;
                        return (
                          <span
                            key={m.model}
                            title={current ? t("currentModel") : undefined}
                            className={`num flex items-baseline gap-1.5 rounded-lg border px-2 py-1 text-xs ${
                              current
                                ? "border-accent/50 bg-accent/10"
                                : "border-line-soft bg-surface-2/50"
                            }`}
                          >
                            <span className="font-mono text-fg">{m.model}</span>
                            <span className="font-semibold text-fg">
                              {t("perMeeting", { usd: usd(m.per_meeting_usd) })}
                            </span>
                            <span className="text-muted">
                              {t("meetingsCount", { n: m.meetings })}
                            </span>
                          </span>
                        );
                      })}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}
