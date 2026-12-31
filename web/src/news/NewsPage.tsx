import { Newspaper, RefreshCw } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type {
  Alert,
  AlertListOut,
  BriefingEntry,
  BriefingOut,
  NewsListOut,
  SourcesOut,
  StoredItem,
} from "../api/types.gen";
import { localTime } from "../components/format";
import { type Translate, useI18n } from "../i18n";

const POLL_MS = 30000;
const IMPORTANT = 7;

const CATEGORY_KEY = {
  stock: "newsCatStock",
  macro: "newsCatMacro",
  policy: "newsCatPolicy",
  earnings: "newsCatEarnings",
  calendar: "newsCatCalendar",
} as const;

const ACTION_KEY = {
  notified: "alertNotified",
  meeting: "alertMeeting",
  heads_up: "alertHeadsUp",
  recorded: "alertRecorded",
} as const;

const WHY_KEY = {
  below_threshold: "whyBelowThreshold",
  not_urgent: "whyNotUrgent",
  blocked_cooldown: "whyBlockedCooldown",
  blocked_cap: "whyBlockedCap",
  blocked_window: "whyBlockedWindow",
  blocked_budget: "whyBlockedBudget",
  check_declined: "whyCheckDeclined",
  not_escalated: "whyNotEscalated",
} as const;

const SOURCE_STATE_KEY = {
  off: "newsSourceOff",
  ok: "newsSourceOk",
  degraded: "newsSourceDegraded",
} as const;

/** Item text comes from outside sources: it is only ever rendered as text,
 * and a link is offered only for https addresses. */
function safeLink(url: string | null | undefined): string | null {
  return url?.startsWith("https://") ? url : null;
}

function scoreTone(score: number): string {
  if (score >= 8) return "bg-down/15 text-down";
  if (score >= IMPORTANT) return "bg-warn/15 text-fg";
  return "bg-surface-2 text-muted";
}

function edgeTone(score: number | undefined): string {
  if (score !== undefined && score >= 8) return "border-down/40";
  if (score !== undefined && score >= IMPORTANT) return "border-warn/40";
  return "border-line-soft";
}

const CARD =
  "flex flex-col gap-1.5 rounded-2xl border bg-surface/80 px-4 py-3 shadow-card sm:flex-row sm:gap-4";
const META = "flex flex-wrap items-center gap-2 text-xs text-muted";
const CHIP = "rounded-md px-1.5 py-0.5";

function When({ at }: { at: string }) {
  const { locale } = useI18n();
  return (
    <span className="num shrink-0 font-mono text-xs text-muted sm:w-28 sm:pt-0.5">
      {localTime(at, locale)}
    </span>
  );
}

function Tickers({ symbols }: { symbols: string[] | null | undefined }) {
  return (
    <>
      {symbols?.map((symbol) => (
        <span
          key={symbol}
          className={`${CHIP} bg-accent/15 font-mono font-semibold text-accent-strong`}
        >
          {symbol}
        </span>
      ))}
    </>
  );
}

function Headline({ text, url }: { text: string; url?: string | null }) {
  const link = safeLink(url);
  return (
    <p className="text-[15px] font-semibold leading-snug text-fg">
      {link ? (
        <a
          href={link}
          target="_blank"
          rel="noopener noreferrer"
          className="hover:underline"
        >
          {text}
        </a>
      ) : (
        text
      )}
    </p>
  );
}

function ItemRow({ stored }: { stored: StoredItem }) {
  const { t } = useI18n();
  const { item, verdict } = stored;
  return (
    <li className={`${CARD} ${edgeTone(verdict?.score)}`}>
      <When at={item.published_at} />
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className={META}>
          <Tickers symbols={item.symbols} />
          <span className={`${CHIP} bg-surface-2`}>
            {t(CATEGORY_KEY[item.category])}
          </span>
          {verdict ? (
            <span
              className={`${CHIP} font-semibold ${scoreTone(verdict.score)}`}
            >
              {t("newsScore", { n: verdict.score })}
            </span>
          ) : (
            <span>{t("newsUnrated")}</span>
          )}
          {item.official && (
            <span className="font-medium text-accent-strong">
              {t("newsOfficial")}
            </span>
          )}
          <span className="sm:ml-auto">{item.source}</span>
        </div>
        <Headline text={item.headline} url={item.url} />
        {verdict?.reason && (
          <p className="text-sm leading-relaxed text-muted">{verdict.reason}</p>
        )}
      </div>
    </li>
  );
}

function BriefingRow({ entry }: { entry: BriefingEntry }) {
  const { t } = useI18n();
  return (
    <li className={`${CARD} ${edgeTone(entry.score)}`}>
      <When at={entry.item.published_at} />
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className={META}>
          <Tickers symbols={entry.item.symbols} />
          <span className={`${CHIP} font-semibold ${scoreTone(entry.score)}`}>
            {t("newsScore", { n: entry.score })}
          </span>
          <span className={`${CHIP} bg-surface-2`}>
            {t(WHY_KEY[entry.reason_queued])}
          </span>
          {entry.consumed_by_meeting_id && (
            <span className="font-mono text-accent-strong">
              {t("newsShownIn", { id: entry.consumed_by_meeting_id })}
            </span>
          )}
          <span className="sm:ml-auto">{entry.item.source}</span>
        </div>
        <Headline text={entry.item.headline} url={entry.item.url} />
        {entry.reason && (
          <p className="text-sm leading-relaxed text-muted">{entry.reason}</p>
        )}
      </div>
    </li>
  );
}

function AlertRow({
  alert,
  stored,
  t,
}: {
  alert: Alert;
  stored: StoredItem | undefined;
  t: Translate;
}) {
  return (
    <li className={`${CARD} ${edgeTone(alert.score)}`}>
      <When at={alert.at} />
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className={META}>
          <Tickers symbols={stored?.item.symbols} />
          <span
            className={`${CHIP} bg-accent/15 font-semibold text-accent-strong`}
          >
            {t(ACTION_KEY[alert.action])}
          </span>
          <span className={`${CHIP} font-semibold ${scoreTone(alert.score)}`}>
            {t("newsScore", { n: alert.score })}
          </span>
          {alert.meeting_id && (
            <span className="font-mono">
              {t("newsOpenMeeting", { id: alert.meeting_id })}
            </span>
          )}
        </div>
        <p className="text-[15px] font-semibold leading-snug text-fg">
          {stored?.item.headline ?? alert.item_id}
        </p>
        {alert.note && (
          <p className="text-sm leading-relaxed text-muted">{alert.note}</p>
        )}
      </div>
    </li>
  );
}

function SourceList({ sources }: { sources: SourcesOut }) {
  const { t } = useI18n();
  return (
    <ul className="flex flex-col gap-2">
      {sources.sources.map((source) => {
        const state = source.state as keyof typeof SOURCE_STATE_KEY;
        const label = SOURCE_STATE_KEY[state]
          ? t(SOURCE_STATE_KEY[state])
          : source.state;
        const dot =
          state === "degraded"
            ? "bg-warn"
            : state === "ok"
              ? "bg-up"
              : "bg-surface-3";
        return (
          <li
            key={source.name}
            title={source.last_error ?? source.note}
            className={`rounded-xl border px-3 py-2 text-xs text-muted ${
              state === "degraded"
                ? "border-warn/40 bg-warn/10"
                : "border-line-soft bg-surface/80"
            }`}
          >
            <span className="flex items-center gap-2">
              <span
                aria-hidden="true"
                className={`h-2 w-2 shrink-0 rounded-full ${dot}`}
              />
              <span className="font-mono font-medium text-fg">
                {source.name}
              </span>
              <span className="ml-auto">{label}</span>
            </span>
            {state !== "off" && (
              <span className="mt-0.5 block pl-4">
                {t("newsSourceSeen", { n: source.items_seen })}
                {source.median_latency_s !== null &&
                  `, ${t("newsLatency", { s: Math.round(source.median_latency_s) })}`}
              </span>
            )}
            {state === "off" && source.note && (
              <span className="mt-0.5 block pl-4">{source.note}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Tickers named most often in the latest items, as bars. */
function Mentioned({ items }: { items: StoredItem[] }) {
  const { t } = useI18n();
  const counts = new Map<string, number>();
  for (const { item } of items) {
    for (const symbol of item.symbols ?? []) {
      counts.set(symbol, (counts.get(symbol) ?? 0) + 1);
    }
  }
  const top = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 8);
  const most = top[0]?.[1] ?? 0;
  if (top.length === 0) return null;
  return (
    <section
      aria-label={t("newsMentioned")}
      className="flex flex-col gap-3 rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card"
    >
      <h2 className="flex items-baseline justify-between text-sm font-semibold text-fg">
        {t("newsMentioned")}
        <span className="text-xs font-normal text-muted">
          {t("newsMentionedNote")}
        </span>
      </h2>
      <ul className="flex flex-col gap-2">
        {top.map(([symbol, n]) => (
          <li key={symbol} className="flex items-center gap-2.5 text-sm">
            <span className="w-14 font-mono font-semibold text-fg">
              {symbol}
            </span>
            <span className="h-2.5 flex-1 rounded-full bg-surface-2">
              <span
                className="block h-2.5 rounded-full bg-accent"
                style={{ width: `${(n / most) * 100}%` }}
              />
            </span>
            <span className="num w-6 text-right text-muted">{n}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-base font-semibold text-fg">{title}</h2>
      {children}
    </section>
  );
}

function Empty({ text }: { text: string }) {
  return (
    <p className="rounded-2xl border border-dashed border-line px-4 py-5 text-center text-sm text-muted">
      {text}
    </p>
  );
}

/** What the news monitor saw and what it woke the room for. Read only. */
export function NewsPage() {
  const { t } = useI18n();
  const [news, setNews] = useState<NewsListOut | null>(null);
  const [alerts, setAlerts] = useState<AlertListOut | null>(null);
  const [sources, setSources] = useState<SourcesOut | null>(null);
  const [briefing, setBriefing] = useState<BriefingOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [important, setImportant] = useState(false);

  const load = useCallback(async () => {
    try {
      const [n, a, s, b] = await Promise.all([
        api.news(important ? IMPORTANT : undefined),
        api.newsAlerts(),
        api.newsSources(),
        api.newsBriefing(),
      ]);
      setBriefing(b);
      setNews(n);
      setAlerts(a);
      setSources(s);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [important]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [load]);

  const enabled = news?.enabled ?? true;
  return (
    <main className="min-h-0 flex-1 overflow-y-auto bg-bg text-fg">
      <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 sm:px-6 lg:grid-cols-[15rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)_18rem]">
        <aside className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <h1 className="flex items-center gap-2 text-2xl font-semibold">
              <Newspaper size={22} className="text-accent" />
              {t("newsPage")}
            </h1>
            <p className="text-sm leading-relaxed text-muted">
              {t("newsHelp")}
            </p>
          </div>
          <div className="flex gap-2">
            <label
              className={`flex min-h-11 flex-1 cursor-pointer items-center gap-2 rounded-xl border px-3 text-sm transition-colors ${
                important
                  ? "border-accent/50 bg-accent/15 text-fg"
                  : "border-line text-muted hover:bg-surface-2 hover:text-fg"
              }`}
            >
              <input
                type="checkbox"
                checked={important}
                onChange={(e) => setImportant(e.target.checked)}
                className="h-4 w-4 accent-[var(--color-accent)]"
              />
              {t("newsScoredOnly")}
            </label>
            <button
              type="button"
              aria-label={t("newsRefresh")}
              title={t("newsRefresh")}
              onClick={() => void load()}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line text-muted transition-colors hover:bg-surface-2 hover:text-fg"
            >
              <RefreshCw size={16} />
            </button>
          </div>
          {enabled && sources && sources.sources.length > 0 && (
            <section className="flex flex-col gap-2">
              <h2 className="text-sm font-semibold text-fg">
                {t("newsSources")}
              </h2>
              <SourceList sources={sources} />
            </section>
          )}
        </aside>
        <div className="flex min-w-0 flex-col gap-6">
          {error && <p className="text-sm text-down">{error}</p>}
          {!enabled && (
            <p className="rounded-xl border border-warn/30 bg-warn/10 px-4 py-2.5 text-sm text-fg">
              {t("newsOff")}
            </p>
          )}
          {enabled && alerts && (
            <Section title={t("newsAlerts")}>
              {alerts.alerts.length === 0 ? (
                <Empty text={t("newsNoAlerts")} />
              ) : (
                <ul className="flex flex-col gap-3">
                  {alerts.alerts.map((alert) => (
                    <AlertRow
                      key={alert.alert_id ?? `${alert.item_id}-${alert.at}`}
                      alert={alert}
                      stored={alerts.items[alert.item_id]}
                      t={t}
                    />
                  ))}
                </ul>
              )}
            </Section>
          )}
          {enabled && briefing && (
            <Section title={t("newsBriefing")}>
              {briefing.waiting.length === 0 ? (
                <Empty text={t("newsBriefingEmpty")} />
              ) : (
                <ul className="flex flex-col gap-3">
                  {briefing.waiting.map((entry) => (
                    <BriefingRow key={entry.item.item_id} entry={entry} />
                  ))}
                </ul>
              )}
              {briefing.consumed.length > 0 && (
                <>
                  <h3 className="mt-2 text-sm font-semibold text-muted">
                    {t("newsShownBefore")}
                  </h3>
                  <ul className="flex flex-col gap-3">
                    {briefing.consumed.map((entry) => (
                      <BriefingRow key={entry.item.item_id} entry={entry} />
                    ))}
                  </ul>
                </>
              )}
            </Section>
          )}
          {enabled && news && (
            <Section title={t("newsLatest")}>
              {news.items.length === 0 ? (
                <Empty text={t("newsEmpty")} />
              ) : (
                <ul className="flex flex-col gap-3">
                  {news.items.map((stored) => (
                    <ItemRow key={stored.item.item_id} stored={stored} />
                  ))}
                </ul>
              )}
            </Section>
          )}
        </div>
        {enabled &&
          news?.items.some((s) => (s.item.symbols ?? []).length > 0) && (
            <aside className="flex flex-col gap-4 lg:col-start-2 xl:col-start-auto">
              <Mentioned items={news.items} />
            </aside>
          )}
      </div>
    </main>
  );
}
