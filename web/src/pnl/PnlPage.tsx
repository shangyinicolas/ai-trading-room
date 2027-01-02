import { ChevronDown, Wallet } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { PortfolioOut, SymbolPnlOut } from "../api/types.gen";
import {
  gainTone,
  localTime,
  money,
  percent,
  signedMoney,
  signedPercent,
} from "../components/format";
import { useI18n } from "../i18n";

const POLL_MS = 15_000;
const CARD =
  "rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5";

/** One part of the sum behind the headline number. */
function Part({
  label,
  help,
  value,
  tone,
}: {
  label: string;
  help: string;
  value: string;
  tone: string;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="text-xs text-muted">{label}</span>
      <span className={`num text-lg font-semibold ${tone}`}>{value}</span>
      <span className="text-xs text-muted">{help}</span>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <span className="flex items-baseline gap-1.5">
      <span className="text-muted">{label}</span>
      <span className="num font-semibold text-fg">{value}</span>
    </span>
  );
}

/** Loss grows left of the centre line, gain right; every row shares `scale`. */
function GainBar({ value, scale }: { value: number; scale: number }) {
  const width = scale > 0 ? (Math.abs(value) / scale) * 50 : 0;
  const side =
    value < 0 ? "right-1/2 rounded-l bg-down" : "left-1/2 rounded-r bg-up";
  return (
    <span aria-hidden="true" className="relative block h-5 w-full">
      <span className="absolute inset-y-0 left-1/2 w-px bg-line" />
      {value !== 0 && (
        <span
          data-testid="gain-bar"
          className={`absolute top-1 h-3 min-w-0.5 ${side}`}
          style={{ width: `${width}%` }}
        />
      )}
    </span>
  );
}

function Row({ row, scale }: { row: SymbolPnlOut; scale: number }) {
  const { t, locale } = useI18n();
  const held = row.price_usd !== null;
  return (
    <li>
      <details className="group">
        <summary className="grid min-h-14 cursor-pointer list-none grid-cols-[minmax(0,1fr)_auto_16px] items-center gap-x-3 gap-y-1 rounded-xl px-3 py-2.5 hover:bg-surface-2/60 sm:grid-cols-[minmax(0,18rem)_minmax(0,1fr)_7rem_16px] sm:gap-x-5 [&::-webkit-details-marker]:hidden">
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-sm font-semibold text-fg">
                {row.symbol}
              </span>
              {row.is_core && (
                <span className="rounded-full border border-line-soft px-2 py-0.5 text-xs text-muted">
                  {t("pnlCore")}
                </span>
              )}
            </span>
            <span className="num flex flex-wrap gap-x-3 text-xs text-muted">
              {held ? (
                <>
                  <span className="whitespace-nowrap">
                    {t("pnlShares", { n: money(row.qty) })}
                  </span>
                  <span className="whitespace-nowrap">
                    {t("pnlCostPrice", {
                      cost: money(row.avg_cost_usd),
                      price: money(row.price_usd),
                    })}
                  </span>
                  {Number(row.realised_usd) !== 0 && (
                    <span className="whitespace-nowrap">
                      {t("pnlRealised")} {signedMoney(row.realised_usd)}
                    </span>
                  )}
                </>
              ) : (
                t("pnlSoldOut")
              )}
            </span>
          </span>
          <span className="order-last col-span-3 sm:order-none sm:col-span-1">
            <GainBar value={Number(row.total_usd)} scale={scale} />
          </span>
          <span className="num flex flex-col items-end gap-0.5">
            <span
              className={`text-sm font-semibold ${gainTone(row.total_usd)}`}
            >
              {signedMoney(row.total_usd)}
            </span>
            {row.total_pct && (
              <span className="text-xs text-muted">
                {signedPercent(row.total_pct)}
              </span>
            )}
          </span>
          <ChevronDown
            size={16}
            aria-hidden="true"
            className="text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
          />
        </summary>
        <div className="mx-3 mt-1 mb-3 flex flex-col gap-3 rounded-xl border border-line-soft bg-surface-2/50 px-3 py-3 text-xs">
          <div className="flex flex-wrap gap-x-5 gap-y-1.5">
            <Fact
              label={t("pnlRealised")}
              value={signedMoney(row.realised_usd)}
            />
            {held && (
              <>
                <Fact
                  label={t("pnlUnrealised")}
                  value={signedMoney(row.unrealised_usd)}
                />
                <Fact
                  label={t("pnlValue")}
                  value={`$${money(row.market_value_usd)}`}
                />
                <Fact label={t("pnlWeight")} value={percent(row.weight_pct)} />
              </>
            )}
          </div>
          {!row.matches_fills && <p className="text-warn">{t("pnlOutside")}</p>}
          {row.trades.length > 0 && (
            <div className="flex flex-col gap-1">
              <h3 className="font-semibold text-fg">{t("pnlTrades")}</h3>
              <ul className="num flex flex-col divide-y divide-line-soft">
                {row.trades.map((trade) => (
                  <li
                    key={`${trade.at}-${trade.side}-${trade.qty}-${trade.price_usd}`}
                    className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 py-1.5"
                  >
                    <span className="w-36 text-muted">
                      {localTime(trade.at, locale)}
                    </span>
                    <span className="text-fg">
                      {t(trade.side === "buy" ? "pnlBuy" : "pnlSell")}{" "}
                      {money(trade.qty)} @ ${money(trade.price_usd)}
                    </span>
                    {trade.realised_usd && (
                      <span
                        className={`ml-auto font-semibold ${gainTone(trade.realised_usd)}`}
                      >
                        {signedMoney(trade.realised_usd)}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </details>
    </li>
  );
}

function Rows({
  title,
  rows,
  scale,
  empty,
}: {
  title: string;
  rows: SymbolPnlOut[];
  scale: number;
  empty?: string;
}) {
  return (
    <section aria-label={title} className={CARD}>
      <h2 className="text-base font-semibold text-fg">{title}</h2>
      {rows.length === 0 ? (
        <p className="mt-2 text-sm text-muted">{empty}</p>
      ) : (
        <ul className="-mx-3 mt-2 divide-y divide-line-soft">
          {rows.map((row) => (
            <Row key={row.symbol} row={row} scale={scale} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Result({ data }: { data: PortfolioOut }) {
  const { t } = useI18n();
  const net = data.net_usd ?? "0";
  const realised = data.realised_usd ?? "0";
  const unrealised = data.unrealised_usd ?? "0";
  const rows = [...data.holdings, ...data.closed];
  const scale = Math.max(0, ...rows.map((r) => Math.abs(Number(r.total_usd))));
  const groups = [
    { label: t("pnlStocks"), value: data.stocks_usd ?? "0" },
    { label: t("pnlCore"), value: data.core_usd ?? "0" },
  ];
  return (
    <>
      <section
        aria-label={t("pnlTotal")}
        className={`${CARD} grid gap-x-10 gap-y-5 lg:grid-cols-[auto_1fr] lg:items-center`}
      >
        <div className="flex flex-col gap-1">
          <span className="text-sm text-muted">{t("pnlTotal")}</span>
          <span className="flex flex-wrap items-baseline gap-x-3">
            <span
              data-testid="pnl-total"
              className={`num text-4xl font-semibold tracking-tight sm:text-5xl ${gainTone(net)}`}
            >
              {signedMoney(net)}
            </span>
            {data.net_pct && (
              <span className={`num text-lg font-semibold ${gainTone(net)}`}>
                {signedPercent(data.net_pct)}
              </span>
            )}
          </span>
          <span className="num flex flex-wrap gap-x-4 text-xs text-muted">
            <span>
              {t("pnlCapital")} ${money(data.capital_usd)}
            </span>
            <span>
              {t("equity")} ${money(data.equity_usd)}
            </span>
            <span>
              {t("cash")} ${money(data.cash_usd)}
            </span>
          </span>
        </div>
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 border-line-soft max-lg:border-t max-lg:pt-4 sm:grid-cols-3 lg:border-l lg:pl-10">
          <Part
            label={t("pnlRealised")}
            help={t("pnlRealisedHelp")}
            value={signedMoney(realised)}
            tone={gainTone(realised)}
          />
          <Part
            label={t("pnlUnrealised")}
            help={t("pnlUnrealisedHelp")}
            value={signedMoney(unrealised)}
            tone={gainTone(unrealised)}
          />
          <Part
            label={t("pnlAiCost")}
            help={t("pnlAiCostHelp")}
            value={signedMoney(
              Number(data.llm_cost_usd) > 0 ? `-${data.llm_cost_usd}` : "0.00",
            )}
            tone="text-fg"
          />
        </div>
      </section>
      {data.core_usd && rows.length > 0 && (
        <div className="grid grid-cols-2 gap-3 sm:gap-5">
          {groups.map((group) => (
            <section
              key={group.label}
              aria-label={group.label}
              className={CARD}
            >
              <h2 className="text-xs text-muted">{group.label}</h2>
              <p
                className={`num mt-0.5 text-xl font-semibold ${gainTone(group.value)}`}
              >
                {signedMoney(group.value)}
              </p>
            </section>
          ))}
        </div>
      )}
      <Rows
        title={t("pnlHoldings")}
        rows={data.holdings}
        scale={scale}
        empty={t(rows.length === 0 ? "pnlNone" : "pnlNoHoldings")}
      />
      {data.closed.length > 0 && (
        <Rows title={t("pnlClosed")} rows={data.closed} scale={scale} />
      )}
      <p className="text-xs text-muted">{t("pnlNote")}</p>
    </>
  );
}

/** Total profit or loss and what each symbol made or lost. */
export function PnlPage() {
  const { t } = useI18n();
  const [data, setData] = useState<PortfolioOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      api.portfolio().then(
        (out) => {
          if (!live) return;
          setData(out);
          setError(null);
        },
        (e: unknown) =>
          live && setError(e instanceof Error ? e.message : String(e)),
      );
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <main className="min-h-0 flex-1 overflow-y-auto bg-bg text-fg">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
        <header className="flex flex-col gap-1">
          <h1 className="flex items-center gap-2 text-2xl font-semibold">
            <Wallet size={22} className="text-accent" />
            {t("pnlPage")}
          </h1>
          <p className="max-w-3xl text-sm text-muted">{t("pnlHelp")}</p>
        </header>
        {error && (
          <p className="text-sm text-down">{data ? t("staleData") : error}</p>
        )}
        {data?.available === false && (
          <p className="rounded-xl border border-warn/30 bg-warn/10 px-4 py-2.5 text-sm text-fg">
            {t("pnlUnavailable")}
          </p>
        )}
        {data?.available && <Result data={data} />}
      </div>
    </main>
  );
}
