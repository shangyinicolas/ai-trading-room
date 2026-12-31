import {
  BarChart3,
  Clock,
  ListChecks,
  Minus,
  Pencil,
  Receipt,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
} from "react";
import type { Event } from "../api/types.gen";
import { useI18n } from "../i18n";
import { stageName } from "../room/stageNames";
import { localTime, percent, text } from "./format";
import { KlineChart, type OrderLines } from "./KlineChart";
import { inline, Markdown } from "./Markdown";
import { RoleAvatar } from "./RoleAvatar";

interface Props {
  event: Event;
  /** The sender's name as shown. */
  name: (roleId: string) => string;
  /** The sender's English name, for avatar initials. */
  avatarName?: (roleId: string) => string;
  isLive: boolean;
  /** This speech is being given now. */
  now?: boolean;
}

/** Set by the chat: the latest order's prices per symbol, drawn on its chart. */
export const OrderLinesContext = createContext<Map<string, OrderLines>>(
  new Map(),
);

/** Set by the chat: clicking a speaker's avatar @mentions them. */
export const MentionContext = createContext<
  ((roleId: string) => void) | undefined
>(undefined);

/** Set by the chat: the user's answer to a change waiting for confirmation. */
export const ConfirmContext = createContext<
  ((sourceSeq: number, accept: boolean) => void) | undefined
>(undefined);

const NOT_ROLES = new Set(["user", "system"]);

type Tone = "info" | "up" | "down" | "warn" | "violet" | "accent";

const TONES: Record<Tone, string> = {
  info: "border-info/30 bg-info/6",
  up: "border-up/30 bg-up/6",
  down: "border-down/30 bg-down/6",
  warn: "border-warn/35 bg-warn/8",
  violet: "border-violet/30 bg-violet/6",
  accent: "border-accent/30 bg-accent/6",
};

const ICON_TONES: Record<Tone, string> = {
  info: "text-info",
  up: "text-up",
  down: "text-down",
  warn: "text-warn",
  violet: "text-violet",
  accent: "text-accent",
};

function Card({
  tone,
  icon,
  children,
}: {
  tone: Tone;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div
      className={`rise my-2 flex gap-3 rounded-xl border px-3.5 py-3 text-sm ${TONES[tone]}`}
    >
      {icon && <span className={`mt-0.5 ${ICON_TONES[tone]}`}>{icon}</span>}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

const BADGE_TONES: Record<Tone, string> = {
  info: "bg-info/15 text-info",
  up: "bg-up/15 text-up",
  down: "bg-down/15 text-down",
  warn: "bg-warn/15 text-warn",
  violet: "bg-violet/15 text-violet",
  accent: "bg-accent/15 text-accent",
};

function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[11px] font-semibold tracking-wide ${BADGE_TONES[tone]}`}
    >
      {children}
    </span>
  );
}

function Meta({
  event,
  name,
  stance,
  now = false,
}: Pick<Props, "event" | "name"> & { stance?: Stance; now?: boolean }) {
  const { t, locale } = useI18n();
  return (
    <div className="mb-1 flex flex-wrap items-baseline gap-x-2 text-xs">
      <span className="text-[13.5px] font-semibold text-fg">
        {name(event.sender)}
      </span>
      {stance && <StanceIcon stance={stance} />}
      {event.symbol && (
        <span className="rounded bg-surface-2 px-1 font-mono text-[11px] text-muted">
          {event.symbol}
        </span>
      )}
      <span className="num text-subtle">{localTime(event.at, locale)}</span>
      {now && (
        <span className="border border-[oklch(0.82_0.15_70/0.45)] px-1.5 font-mono text-[10px] tracking-[0.16em] text-[var(--r-amber,var(--warn))]">
          {t("speakingNow")}
        </span>
      )}
      {event.parent_seq !== null && (
        <span className="text-subtle">
          {t("replyTo", { seq: event.parent_seq })}
        </span>
      )}
    </div>
  );
}

function Avatar({
  event,
  name,
  avatarName,
}: Pick<Props, "event" | "name" | "avatarName">) {
  const mentionHandler = useContext(MentionContext);
  if (NOT_ROLES.has(event.sender)) return null;
  return (
    <RoleAvatar
      roleId={event.sender}
      name={(avatarName ?? name)(event.sender)}
      label={name(event.sender)}
      onMention={mentionHandler}
      size="sm"
    />
  );
}

function ChartCard({ event }: { event: Event }) {
  const { t } = useI18n();
  const lines = useContext(OrderLinesContext).get(event.symbol ?? "");
  return (
    <div className="rise my-3 rounded-xl border border-line-soft bg-surface px-3 pt-2.5 pb-1 shadow-card">
      <div className="mb-1 flex items-center gap-2 text-xs text-muted">
        <BarChart3 size={14} className="text-accent" />
        <span className="font-semibold text-fg">
          {t("daily", { symbol: event.symbol ?? "" })}
        </span>
        <span className="text-subtle">· {text(event.content.source)}</span>
      </div>
      <KlineChart content={event.content} lines={lines} />
    </div>
  );
}

function Countdown({ event, isLive }: { event: Event; isLive: boolean }) {
  const { t, word } = useI18n();
  const state = text(event.content.state);
  const seconds = Number(event.content.seconds);
  const [now, setNow] = useState(() => Date.now());
  const running = isLive && (state === "started" || state === "restarted");
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  const endsAt = new Date(event.at).getTime() + seconds * 1000;
  const left = Math.max(0, Math.round((endsAt - now) / 1000));
  return (
    <Card tone="warn" icon={<Clock size={16} />}>
      <span className="font-medium text-fg">
        {t("countdown", { state: word(state) })}
      </span>
      {running && (
        <span className="text-muted">
          {": "}
          <span className="num font-semibold text-warn">
            {t("countdownLeft", { left })}
          </span>
        </span>
      )}
    </Card>
  );
}

type Stance = "bullish" | "bearish" | "neutral";

/** Debaters argue one side by role, so their stance needs no model output. */
const ROLE_STANCE: Record<string, Stance> = {
  bull_researcher: "bullish",
  bear_researcher: "bearish",
};

function asStance(value: unknown): Stance | undefined {
  return value === "bullish" || value === "bearish" || value === "neutral"
    ? value
    : undefined;
}

const STANCE_STYLE: Record<Stance, string> = {
  bullish: "text-up",
  bearish: "text-down",
  neutral: "text-subtle",
};

function StanceIcon({ stance, size = 14 }: { stance: Stance; size?: number }) {
  const { t } = useI18n();
  const label = t(
    stance === "bullish"
      ? "stanceBullish"
      : stance === "bearish"
        ? "stanceBearish"
        : "stanceNeutral",
  );
  const Icon =
    stance === "bullish"
      ? TrendingUp
      : stance === "bearish"
        ? TrendingDown
        : Minus;
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className={`inline-flex shrink-0 ${STANCE_STYLE[stance]}`}
    >
      <Icon size={size} />
    </span>
  );
}

/** An analyst report: its overall view up top, one arrow per claim. */
function Claims({ content }: { content: Record<string, unknown> }) {
  const claims = content.claims as Record<string, unknown>[];
  return (
    <ul className="space-y-1.5">
      {claims.map((claim) => (
        <li key={text(claim.text)} className="flex gap-2">
          <span className="mt-0.5">
            <StanceIcon stance={asStance(claim.stance) ?? "neutral"} />
          </span>
          <span className="text-sm leading-relaxed text-fg">
            {inline(text(claim.text))}
          </span>
        </li>
      ))}
    </ul>
  );
}

function ratingTone(rating: string): Tone {
  if (/buy|overweight/.test(rating)) return "up";
  if (/sell|underweight/.test(rating)) return "down";
  return "info";
}

function orderTone(status: string): Tone {
  if (/rejected|error/.test(status)) return "down";
  if (/cancel/.test(status)) return "warn";
  if (/filled|sent|ok/.test(status)) return "up";
  return "accent";
}

const DS_SOURCES = {
  "data servers": "dsSourceDataServers",
  account: "dsSourceAccount",
  breadth: "dsSourceBreadth",
  bars: "dsSourceBars",
  quote: "dsSourceQuote",
  news: "dsSourceNews",
  earnings: "dsSourceEarnings",
} as const;

const DS_STATES = {
  ok: "dsStateOk",
  stale: "dsStateStale",
  missing: "dsStateMissing",
  note: "dsStateNote",
} as const;

const DS_STYLE: Record<keyof typeof DS_STATES, string> = {
  ok: "bg-surface-2 text-muted",
  note: "bg-surface text-subtle",
  stale: "bg-warn/15 text-warn",
  missing: "bg-down/15 text-down",
};

/** The pre-meeting data check as one compact row, a tag per source. */
function DataStatusRow({ event }: { event: Event }) {
  const { t } = useI18n();
  const items = Array.isArray(event.content.items)
    ? (event.content.items as Record<string, unknown>[])
    : [];
  const symbol = event.content.scope === "symbol" ? event.content.symbol : null;
  return (
    <div className="my-1 flex flex-wrap items-center gap-1.5 pl-10 text-[11px] text-subtle">
      <span className="font-semibold">
        {t("dataStatus")}
        {symbol ? ` · ${text(symbol)}` : ""}
      </span>
      {items.map((item) => {
        const source = text(item.source);
        const state = text(item.state);
        const sourceKey = DS_SOURCES[source as keyof typeof DS_SOURCES];
        const stateKey = DS_STATES[state as keyof typeof DS_STATES];
        const name = sourceKey ? t(sourceKey) : source;
        const stateWord = stateKey ? t(stateKey) : state;
        const detail = text(item.detail);
        const label = detail
          ? `${name}: ${stateWord}, ${detail}`
          : `${name}: ${stateWord}`;
        const flagged = state === "stale" || state === "missing";
        return (
          <span
            key={source}
            role="img"
            aria-label={label}
            title={label}
            data-state={state}
            className={`rounded px-1.5 py-0.5 ${DS_STYLE[state as keyof typeof DS_STYLE] ?? DS_STYLE.note}`}
          >
            {name}
            {flagged ? ` ! ${stateWord}` : ""}
          </span>
        );
      })}
    </div>
  );
}

export function EventItem({
  event,
  name,
  avatarName,
  isLive,
  now = false,
}: Props) {
  const i18n = useI18n();
  const { t, word } = i18n;
  const c = event.content;
  switch (event.type) {
    case "status":
      if (c.skipped) {
        return (
          <p className="my-3 text-center text-[11px] text-subtle">
            {t("stageSkipped", { stage: stageName(text(c.stage), i18n) })}
            {event.symbol ? ` · ${event.symbol}` : ""}
          </p>
        );
      }
      if (c.noted !== undefined) {
        return (
          <p className="my-1 pl-10 text-xs text-subtle">
            {t("managerNoted", { text: text(c.noted) })}
          </p>
        );
      }
      // Bookkeeping statuses (dropped claims) carry no stage to show.
      if (typeof c.stage !== "string") return null;
      return (
        <div className="my-5 flex items-center gap-3">
          <span className="h-px flex-1 bg-line-soft" />
          <span className="rounded-full border border-line-soft bg-surface px-3 py-1 text-[11px] font-semibold tracking-wide text-muted uppercase">
            {stageName(text(c.stage), i18n)}
            {event.symbol ? ` · ${event.symbol}` : ""}
          </span>
          <span className="h-px flex-1 bg-line-soft" />
        </div>
      );
    case "chart":
      return <ChartCard event={event} />;
    case "list_review": {
      const items = (key: string) =>
        (Array.isArray(c[key]) ? c[key] : []) as Record<string, unknown>[];
      const line = (label: string, key: string, tone: string) =>
        items(key).map((item) => (
          <li key={`${key}-${text(item.symbol)}`}>
            <span className={`font-semibold ${tone}`}>
              {label} {text(item.symbol)}
            </span>
            <span className="text-muted">: {text(item.reason)}</span>
          </li>
        ));
      return (
        <Card tone="violet" icon={<ListChecks size={16} />}>
          <Meta event={event} name={name} />
          <ul className="space-y-1">
            {line(t("added"), "adds", "text-up")}
            {line(t("removed"), "removes", "text-down")}
            {line(t("picked"), "picks", "text-violet")}
          </ul>
          {items("dropped").length > 0 && (
            <ul className="mt-1.5 text-xs text-subtle">
              {items("dropped").map((item) => (
                <li key={`dropped-${text(item.symbol)}-${text(item.why)}`}>
                  {t("ignored")} {text(item.symbol)}: {text(item.why)}
                </li>
              ))}
            </ul>
          )}
        </Card>
      );
    }
    case "speech": {
      const stance = asStance(c.view) ?? ROLE_STANCE[event.sender];
      const claims = Array.isArray(c.claims) && c.claims.length > 0;
      return (
        <div
          data-now={now ? "true" : undefined}
          className={`rise my-1 flex gap-2.5 py-2.5 ${
            now
              ? "-ml-3 border-l-2 border-[var(--r-amber)] bg-[linear-gradient(90deg,oklch(0.82_0.15_70/0.07),transparent_70%)] pl-2.5"
              : ""
          }`}
        >
          <div className="pt-0.5">
            <Avatar event={event} name={name} avatarName={avatarName} />
          </div>
          <div className="min-w-0 flex-1">
            <Meta event={event} name={name} stance={stance} now={now} />
            <div className="text-[var(--r-ink2,var(--fg))]">
              {claims ? (
                <Claims content={c} />
              ) : (
                <Markdown
                  text={text(c.text)}
                  className="text-[13.5px] leading-[1.7]"
                />
              )}
            </div>
          </div>
        </div>
      );
    }
    case "user_message":
      return (
        <div className="rise my-3 ml-auto max-w-[85%] rounded-xl rounded-tr-sm bg-accent px-3.5 py-2.5 text-sm text-accent-fg shadow-card">
          {text(c.text)}
        </div>
      );
    case "decision": {
      const rating = text(c.rating).toLowerCase();
      return (
        <Card tone={ratingTone(rating)}>
          <Meta event={event} name={name} />
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={ratingTone(rating)}>{rating.toUpperCase()}</Badge>
            <span className="text-muted">
              {t("target")}{" "}
              <span className="num font-semibold text-fg">
                {percent(c.target_weight_pct)}
              </span>
            </span>
            {c.clamped === true && (
              <span className="text-xs text-warn">{t("clamped")}</span>
            )}
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-muted">
            {text(c.rationale)}
          </p>
        </Card>
      );
    }
    case "modification":
      return <Modification event={event} />;
    case "countdown":
      return <Countdown event={event} isLive={isLive} />;
    case "order_status": {
      const status = text(c.status);
      return (
        <Card tone={orderTone(status)} icon={<Receipt size={16} />}>
          <Meta event={event} name={name} />
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-fg">{t("order")}</span>
            <Badge tone={orderTone(status)}>{word(status)}</Badge>
            {c.qty !== undefined && (
              <span className="num text-muted">
                {word(text(c.side))} {text(c.qty)} @ {text(c.limit_price_usd)}
              </span>
            )}
          </div>
          {Array.isArray(c.reasons) && c.reasons.length > 0 && (
            <ul className="mt-1.5 list-disc pl-4 text-xs text-muted">
              {c.reasons.map((reason) => (
                <li key={text(reason)}>{text(reason)}</li>
              ))}
            </ul>
          )}
        </Card>
      );
    }
    case "invitation": {
      const invited = (Array.isArray(c.invited) ? c.invited : []).map((id) =>
        name(String(id)),
      );
      const stage = stageName(text(c.stage), i18n);
      return (
        <p className="my-1 pl-10 text-xs text-muted">
          {invited.length > 0
            ? t("invited", {
                name: name(event.sender),
                who: invited.join(", "),
                stage,
              })
            : t("invitedNobody", { name: name(event.sender), stage })}
          {c.reason ? (
            <span className="text-subtle"> · {text(c.reason)}</span>
          ) : null}
          {c.fallback ? (
            <span className="ml-1.5 rounded bg-warn/15 px-1.5 text-[10px] text-warn">
              {t("invitationFallback")}
            </span>
          ) : null}
        </p>
      );
    }
    case "absence":
      return (
        <p className="my-1 pl-10 text-xs text-subtle">
          {t("absent", { name: name(event.sender), reason: text(c.reason) })}
        </p>
      );
    case "data_status":
      return <DataStatusRow event={event} />;
    case "error":
      return (
        <Card tone="down">
          <span className="text-down">{text(c.message)}</span>
        </Card>
      );
    default:
      return (
        <details className="group my-1 pl-10 text-xs text-subtle">
          <summary className="cursor-pointer hover:text-muted">
            {name(event.sender)} {word(event.type)}: {text(c.tool ?? "")}
          </summary>
          <pre className="mt-1 overflow-x-auto rounded-lg bg-surface-2 p-2 font-mono text-[11px] text-muted">
            {JSON.stringify(c, null, 2)}
          </pre>
        </details>
      );
  }
}

const CHANGE_STATES = [
  ["awaiting_confirmation", "changeAwaiting"],
  ["applied", "changeApplied"],
  ["dismissed", "changeDismissed"],
  ["lapsed", "changeLapsed"],
  ["proposed", "changeProposed"],
] as const;

/** A change to a decision; one that adds risk waits for Confirm. */
function Modification({ event }: { event: Event }) {
  const { t } = useI18n();
  const onConfirm = useContext(ConfirmContext);
  const c = event.content;
  const [state, label] =
    CHANGE_STATES.find(([key]) => c[key] !== undefined) ?? CHANGE_STATES[4];
  const change = c[state] as Record<string, unknown> | undefined;
  const summary = `${text(change?.symbol)} ${text(change?.field)}${
    change?.value ? ` → ${text(change.value)}` : ""
  }`;
  const seq = typeof c.source_seq === "number" ? c.source_seq : undefined;
  if (state === "awaiting_confirmation") {
    return (
      <div className="my-2 ml-10 rounded-lg border border-violet/30 bg-violet/6 px-3 py-2 text-sm text-violet">
        <p className="flex items-center gap-1.5">
          <Pencil size={13} />
          {t("changeAwaiting")}: {summary}
        </p>
        {onConfirm && seq !== undefined && (
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className="rounded-md bg-accent px-3 py-1 text-xs font-semibold text-accent-fg hover:bg-accent-strong"
              onClick={() => onConfirm(seq, true)}
            >
              {t("confirmChange")}
            </button>
            <button
              type="button"
              className="rounded-md border border-line px-3 py-1 text-xs text-muted hover:text-fg"
              onClick={() => onConfirm(seq, false)}
            >
              {t("dismissChange")}
            </button>
          </div>
        )}
      </div>
    );
  }
  return (
    <p className="my-1.5 flex items-center gap-1.5 pl-10 text-sm text-violet">
      <Pencil size={13} />
      {t(label)}: {summary}
    </p>
  );
}
