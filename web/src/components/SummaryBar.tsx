import type { SummaryOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { money } from "./format";

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col leading-tight">
      <span className="text-[10px] font-medium tracking-wide text-subtle uppercase">
        {label}
      </span>
      <span className="num text-sm font-semibold text-fg">{value}</span>
    </div>
  );
}

export function SummaryBar({
  summary,
  connected,
}: {
  summary: SummaryOut | null;
  connected: boolean;
}) {
  const { t } = useI18n();
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
      <span
        className={`flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${
          connected ? "bg-up/12 text-up" : "bg-down/12 text-down"
        }`}
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${connected ? "animate-pulse bg-up" : "bg-down"}`}
        />
        {connected ? t("live") : t("notConnected")}
      </span>
      {summary && (
        <>
          <Stat label={t("equity")} value={`$${money(summary.equity_usd)}`} />
          <Stat label={t("cash")} value={`$${money(summary.cash_usd)}`} />
          <div className="hidden sm:block">
            <Stat
              label={t("llmCost")}
              value={`$${Number(summary.llm_cost_usd).toFixed(4)}`}
            />
          </div>
        </>
      )}
    </div>
  );
}
