import { X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Event, RolesOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { ChatPanel } from "./ChatPanel";

/** A stage divider: kept under a role filter so the speeches keep their
 * context. */
function isDivider(e: Event): boolean {
  return (
    e.type === "status" &&
    typeof e.content.stage === "string" &&
    e.content.skipped !== true
  );
}

/** What people say, as opposed to the machinery around it (tool calls,
 * charts, data checks, orders). */
const SPOKEN = new Set<Event["type"]>(["speech", "decision", "user_message"]);

/** The events the transcript lists: one sender's (with the stage dividers
 * that lead to them), those on one symbol or on none, and with `speechOnly`
 * only what people say. */
export function transcriptEvents(
  events: Event[],
  {
    role = null,
    symbol = null,
    speechOnly = false,
  }: {
    role?: string | null;
    symbol?: string | null;
    speechOnly?: boolean;
  },
): Event[] {
  let out = symbol
    ? events.filter((e) => !e.symbol || e.symbol === symbol)
    : events;
  if (role || speechOnly) {
    const kept = out.filter(
      (e) =>
        isDivider(e) ||
        ((!role || e.sender === role) && (!speechOnly || SPOKEN.has(e.type))),
    );
    // A divider with none of the role's events after it says nothing.
    out = kept.filter(
      (e, i) =>
        !isDivider(e) ||
        (i + 1 < kept.length && !isDivider(kept[i + 1] as Event)),
    );
  }
  return out;
}

/** The speech being given at the end of `events`: the speaker's latest, or
 * the latest of anyone's when no speaker is named. */
export function currentSpeech(
  events: Event[],
  speaker?: string | null,
): number | null {
  if (speaker === null) return null;
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i] as Event;
    if (e.type === "speech" && (speaker === undefined || e.sender === speaker))
      return e.seq;
  }
  return null;
}

/** The meeting's speeches beside an analysis page (the radar, the river):
 * the room's transcript in its own scroll box, with a count and an optional
 * "only this role" filter. */
export function TranscriptPanel({
  events,
  roles,
  isLive,
  follow,
  nowSeq,
  role = null,
  symbol = null,
  roleName,
  onClearRole,
  className = "",
  titled = true,
}: {
  /** The events up to the replay cursor. */
  events: Event[];
  roles: RolesOut | null;
  isLive: boolean;
  /** Keep the newest line in view. */
  follow: boolean;
  /** The speech being given now, marked in amber. */
  nowSeq: number | null;
  role?: string | null;
  symbol?: string | null;
  roleName: (roleId: string) => string;
  onClearRole?: () => void;
  /** Sizes the panel: it fills it, the list scrolling inside. */
  className?: string;
  /** Name the panel; a tab named for it already does. */
  titled?: boolean;
}) {
  const { t } = useI18n();
  const box = useRef<HTMLDivElement | null>(null);
  const [speechOnly, setSpeechOnly] = useState(readSpeechOnly);
  const toggleSpeechOnly = () =>
    setSpeechOnly((old) => {
      storeSpeechOnly(!old);
      return !old;
    });
  const listed = useMemo(
    () => transcriptEvents(events, { role, symbol, speechOnly }),
    [events, role, symbol, speechOnly],
  );
  const speeches = listed.filter((e) => e.type === "speech").length;
  // Keep the speech marked "now" in view: lines after it (tool calls, a
  // divider) can push it above the newest line, and a seek back can leave
  // the box scrolled past it.
  useEffect(() => {
    const el = box.current;
    if (!el || nowSeq === null || listed.length === 0) return;
    const now = el.querySelector<HTMLElement>("[data-now]");
    if (!now) return;
    const top = now.offsetTop;
    if (top < el.scrollTop || top > el.scrollTop + el.clientHeight - 48)
      el.scrollTop = Math.max(0, top - 8);
  }, [nowSeq, listed.length]);
  return (
    <section
      aria-label={t("transcriptTitle")}
      data-testid="transcript-panel"
      className={`transcript flex min-h-0 flex-col ${className}`}
    >
      <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-[var(--t-line)] px-4 py-2">
        <p className="flex items-baseline gap-2">
          {titled && (
            <span className="text-[13px] font-semibold text-[var(--t-ink)]">
              {t("transcriptTitle")}
            </span>
          )}
          <span className="num font-mono text-[11px] text-[var(--t-ink3)]">
            {t("transcriptCount", { n: speeches })}
          </span>
        </p>
        <button
          type="button"
          aria-pressed={speechOnly}
          onClick={toggleSpeechOnly}
          className={`flex h-7 items-center rounded-full border px-2.5 text-xs transition-colors ${
            speechOnly
              ? "border-[var(--t-chip-edge)] bg-[var(--t-chip)] text-[var(--t-ink)]"
              : "border-[var(--t-line)] text-[var(--t-ink3)] hover:text-[var(--t-ink)]"
          } ml-auto`}
        >
          {t("transcriptSpeechOnly")}
        </button>
        {role && (
          <span className="flex h-7 items-center gap-1 rounded-full border border-[var(--t-chip-edge)] bg-[var(--t-chip)] pr-1 pl-2.5 text-xs text-[var(--t-ink)]">
            {t("transcriptOnly", { role: roleName(role) })}
            {onClearRole && (
              <button
                type="button"
                onClick={onClearRole}
                aria-label={t("transcriptClear")}
                title={t("transcriptClear")}
                className="flex h-6 w-6 items-center justify-center rounded-full text-[var(--t-ink3)] hover:bg-white/10 hover:text-[var(--t-ink)]"
              >
                <X size={13} />
              </button>
            )}
          </span>
        )}
      </div>
      <div
        ref={box}
        data-part="transcript-scroll"
        className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain"
      >
        <ChatPanel
          events={listed}
          roles={roles}
          isLive={isLive}
          scrollRef={box}
          follow={follow}
          nowSeq={nowSeq}
        />
      </div>
    </section>
  );
}

const SPEECH_ONLY_KEY = "ai-trader.transcript.speechOnly";

/** Only speeches unless the user asked for everything; on by default. */
function readSpeechOnly(): boolean {
  try {
    return localStorage.getItem(SPEECH_ONLY_KEY) !== "false";
  } catch {
    return true;
  }
}

function storeSpeechOnly(on: boolean) {
  try {
    localStorage.setItem(SPEECH_ONLY_KEY, String(on));
  } catch {
    // Private mode: the choice lasts for this page only.
  }
}
