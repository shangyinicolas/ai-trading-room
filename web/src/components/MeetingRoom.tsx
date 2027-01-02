import {
  ChevronRight,
  History,
  Menu,
  MessagesSquare,
  Users,
} from "lucide-react";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, isLoggedOut } from "../api/client";
import type {
  AttendanceOut,
  Event,
  MeetingOut,
  RolesOut,
  ScheduleTodayOut,
  SummaryOut,
  WatchlistOut,
} from "../api/types.gen";
import { GrowthBanner } from "../growth/GrowthNav";
import { useI18n } from "../i18n";
import { meetingPresence } from "../people/presence";
import { Agenda, AgendaStrip, clock } from "../room/Agenda";
import { meetingAgenda } from "../room/agendaModel";
import { ZoneLegend } from "../room/Legend";
import type { TableCard } from "../room/RoundTable";
import {
  calledAt as calledAtOf,
  dataCheck,
  duration,
  lastSpeech,
  rosterOf,
  speechCounts,
} from "../room/roomModel";
import { roomState } from "../room/roomState";
import { Stage } from "../room/Stage";
import { stageName } from "../room/stageNames";
import { MEDIUM, useMedia, WIDE } from "../room/useMedia";
import { WaitingArea } from "../room/WaitingArea";
import type { View } from "../shell/nav";
import { useMeetingSocket } from "../state/useMeetingSocket";
import { ChatPanel } from "./ChatPanel";
import { Drawer } from "./Drawer";
import { gainTone, money, signedMoney } from "./format";
import { HistoryPanel } from "./HistoryPanel";
import { MeetingList } from "./MeetingList";
import { MessageInput } from "./MessageInput";
import { splitMeetings } from "./meetings";
import { QuietBanner } from "./QuietBanner";
import { RolePanel } from "./RolePanel";
import { WatchlistPanel } from "./WatchlistPanel";

type DrawerName = "meetings" | "roles" | "history" | null;

const NO_EVENTS: Event[] = [];

interface Props {
  onLoggedOut: () => void;
  /** Used by the growth banner; the top bar lives in the app shell. */
  onNavigate?: (view: View) => void;
  /** The status line opens the full-page mind radar for this meeting. */
  onOpenSphere?: (meetingId: string) => void;
}

function HeaderButton({
  label,
  onClick,
  children,
  showLabel = true,
}: {
  label: string;
  onClick: () => void;
  children: ReactNode;
  showLabel?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className="flex h-9 shrink-0 items-center gap-[7px] border border-[var(--r-edge)] bg-[oklch(0.17_0.02_200)] px-2.5 text-[13px] text-[var(--r-ink2)] transition-colors hover:text-[var(--r-ink)]"
      onClick={onClick}
    >
      {children}
      {showLabel && <span className="hidden sm:inline">{label}</span>}
    </button>
  );
}

/** Ticks once a second while `on`. */
function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [on]);
  return now;
}

function Stat({
  label,
  value,
  extra,
}: {
  label: string;
  value: string;
  extra?: string;
}) {
  return (
    <div className="flex flex-col leading-tight">
      <span className="font-mono text-[10px] tracking-[0.18em] text-[var(--r-ink3)]">
        {label}
      </span>
      <span className="num font-mono text-[15px] font-semibold text-[var(--r-ink)]">
        {value}
        {extra && (
          <small className="ml-1.5 text-xs font-normal text-[var(--r-ink3)]">
            {extra}
          </small>
        )}
      </span>
    </div>
  );
}

const compactMoney = (value: string | null | undefined, locale: string) =>
  value === undefined || value === null
    ? "?"
    : `$${new Intl.NumberFormat(locale, {
        notation: "compact",
        maximumFractionDigits: 2,
      }).format(Number(value))}`;

const cents = (value: string | undefined) =>
  value === undefined ? "?" : Number(value).toFixed(2);

export function MeetingRoom({ onLoggedOut, onNavigate, onOpenSphere }: Props) {
  const i18n = useI18n();
  const { t, word, locale } = i18n;
  // >= 1280: agenda | table | transcript. 1024-1279: the same, narrower.
  // Narrower: the table on top, a one-line agenda, then the transcript.
  const wide = useMedia(WIDE);
  const medium = useMedia(MEDIUM) && !wide;
  const strip = !wide && !medium;
  const transcriptScroll = useRef<HTMLDivElement | null>(null);
  const { room, connected, send, ingest } = useMeetingSocket();
  const [meetings, setMeetings] = useState<MeetingOut[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [roles, setRoles] = useState<RolesOut | null>(null);
  const [attendance, setAttendance] = useState<AttendanceOut | null>(null);
  const [summary, setSummary] = useState<SummaryOut | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistOut | null>(null);
  const [pending, setPending] = useState(0);
  const [insert, setInsert] = useState<{ text: string; nonce: number } | null>(
    null,
  );
  // A past meeting can be replayed: how many of its events are shown (null:
  // all of them).
  const [cursor, setCursor] = useState<number | null>(null);
  const [showWaiting, setShowWaiting] = useState(false);
  const mention = useCallback((roleId: string) => {
    setInsert((current) => ({
      text: `@${roleId} `,
      nonce: (current?.nonce ?? 0) + 1,
    }));
    setDrawer(null);
  }, []);
  const [drawer, setDrawer] = useState<DrawerName>(null);
  const [isStale, setStale] = useState(false);
  const [today, setToday] = useState<ScheduleTodayOut | null>(null);
  const closeDrawer = useCallback(() => setDrawer(null), []);

  const refresh = useCallback(async () => {
    try {
      const [list, sum, considered] = await Promise.all([
        api.meetings(),
        api.summary(),
        api.watchlist(),
      ]);
      setMeetings(list);
      setSummary(sum);
      setWatchlist(considered);
      setStale(false);
      // The growth badge is a nicety: never let it mark the room stale.
      api.reflections().then(
        (growth) => setPending(growth.pending),
        () => {},
      );
      api.scheduleToday().then(setToday, () => {});
    } catch (error) {
      // Final review I3: a network blip must not throw the user out.
      if (isLoggedOut(error)) onLoggedOut();
      else setStale(true);
    }
  }, [onLoggedOut]);

  useEffect(() => {
    void refresh();
    void api.roles().then(setRoles, (error: unknown) => {
      if (isLoggedOut(error)) onLoggedOut();
    });
    // Who waits at the door: without it everyone of the kind is seated.
    void api.attendance().then(setAttendance, (error: unknown) => {
      if (isLoggedOut(error)) onLoggedOut();
    });
    const timer = setInterval(() => void refresh(), 15_000);
    return () => clearInterval(timer);
  }, [refresh, onLoggedOut]);

  // Nothing picked yet and a meeting is running: open it, once.
  const autoPicked = useRef(false);
  useEffect(() => {
    if (autoPicked.current || selected !== null) return;
    const live = meetings.find(
      (m) => m.status === "running" || room.running.includes(m.meeting_id),
    );
    if (live) {
      autoPicked.current = true;
      setSelected(live.meeting_id);
    }
  }, [meetings, room.running, selected]);

  const knownIds = useMemo(
    () => new Set(meetings.map((m) => m.meeting_id)),
    [meetings],
  );
  const eventMeetingIds = Object.keys(room.events).join(",");
  useEffect(() => {
    if (eventMeetingIds.split(",").some((id) => id && !knownIds.has(id))) {
      void refresh();
    }
  }, [eventMeetingIds, knownIds, refresh]);

  // Opening a meeting loads its full history (replay) once.
  useEffect(() => {
    setCursor(null);
    if (selected === null) return;
    void api
      .events(selected)
      .then((events) =>
        ingest({ type: "catch_up", meeting_id: selected, events }),
      );
  }, [selected, ingest]);

  const meeting = meetings.find((m) => m.meeting_id === selected) ?? null;
  // A stable empty list: a new array each render would rebuild the room.
  const allEvents = (selected ? room.events[selected] : undefined) ?? NO_EVENTS;
  const isLive =
    meeting !== null &&
    (meeting.status === "running" || room.running.includes(meeting.meeting_id));
  const replaying = !isLive && cursor !== null && cursor < allEvents.length;
  const events = useMemo(
    () =>
      replaying && cursor !== null ? allEvents.slice(0, cursor) : allEvents,
    [allEvents, replaying, cursor],
  );
  // Mid-replay the room shows that moment as it was live.
  const asLive = isLive || replaying;

  const kind = meeting?.kind ?? null;
  const present = useMemo(
    () => meetingPresence({ kind, roles, attendance, live: asLive, events }),
    [kind, roles, attendance, asLive, events],
  );
  const everyone = useMemo(
    () =>
      meetingPresence({
        kind,
        roles,
        attendance,
        live: isLive,
        events: allEvents,
      }),
    [kind, roles, attendance, isLive, allEvents],
  );
  const roster = useMemo(
    () => (meeting ? rosterOf(everyone, allEvents) : []),
    [meeting, everyone, allEvents],
  );
  const state = useMemo(
    () => roomState(events, present, { live: asLive }),
    [events, present, asLive],
  );
  const agenda = useMemo(
    () =>
      meetingAgenda(events, { live: asLive, symbols: meeting?.symbols ?? [] }),
    [events, asLive, meeting],
  );
  const counts = useMemo(() => speechCounts(events), [events]);
  const called = useMemo(() => {
    const out: Record<string, string> = {};
    for (const [id, at] of Object.entries(calledAtOf(events)))
      out[id] = clock(at, locale);
    return out;
  }, [events, locale]);
  const speaking = useMemo(
    () => (state.speaker ? [state.speaker] : []),
    [state.speaker],
  );
  const now = useNow(isLive);
  const speech = lastSpeech(events, state.speaker);
  const momentMs = replaying
    ? Date.parse(allEvents[cursor ?? 0]?.at ?? "") || now
    : now;
  const speakerFor = speech ? duration(momentMs - Date.parse(speech.at)) : null;
  const displayNames = useMemo(
    () => new Map(roles?.roles.map((r) => [r.id, r.display_name]) ?? []),
    [roles],
  );
  const roleName = useCallback(
    (id: string) => word(id, displayNames.get(id)),
    [word, displayNames],
  );
  const openMind =
    selected && onOpenSphere ? () => onOpenSphere(selected) : undefined;

  const data = dataCheck(events);
  const cards: TableCard[] = meeting
    ? [
        {
          title: agenda.topic
            ? t("briefDoc", { symbol: agenda.topic.symbol })
            : t("briefDocPlain"),
          sub: agenda.topic?.stage
            ? stageName(agenda.topic.stage, i18n)
            : word(meeting.kind),
          zone: "analysis",
        },
        {
          title: t("dataStatusCard"),
          sub: data
            ? t("roomDataSub", { n: data.sources, bad: data.bad })
            : "—",
          zone: "trading",
        },
      ]
    : [];

  const stageTitle = meeting
    ? meeting.symbols.length > 0
      ? t("stageTitle", {
          symbols: meeting.symbols.join(", "),
          kind: word(meeting.kind),
        })
      : word(meeting.kind)
    : t("liveMeeting");

  const failure = (error: unknown) =>
    error instanceof Error ? error.message : t("requestFailed");

  const changeList = async (action: () => Promise<WatchlistOut>) => {
    try {
      setWatchlist(await action());
      return null;
    } catch (error) {
      return failure(error);
    }
  };

  const startMeeting = async () => {
    try {
      const { meeting_id } = await api.startMeeting("premarket");
      await refresh();
      setSelected(meeting_id);
      setDrawer(null);
      return null;
    } catch (error) {
      return failure(error);
    }
  };

  const split = useMemo(() => splitMeetings(meetings, new Date()), [meetings]);
  const sorted = useMemo(
    () =>
      [...meetings].sort(
        (a, b) => Date.parse(b.started_at) - Date.parse(a.started_at),
      ),
    [meetings],
  );
  const select = (id: string) => {
    setSelected(id);
    setDrawer(null);
  };

  const sendText = (text: string) => {
    send({ type: "message", meeting_id: selected, text });
  };

  const confirmChange = (sourceSeq: number, accept: boolean) => {
    if (selected === null) return;
    send({
      type: "confirm_change",
      meeting_id: selected,
      source_seq: sourceSeq,
      accept,
    });
  };

  const optionLabel = (m: MeetingOut, short = false) => {
    const what =
      m.symbols.length > 0
        ? `${m.symbols.slice(0, 2).join(", ")}${m.symbols.length > 2 ? ` +${m.symbols.length - 2}` : ""}`
        : word(m.kind);
    const when = new Date(m.started_at).toLocaleString(locale, {
      month: "2-digit",
      day: "2-digit",
      ...(short ? {} : { hour: "2-digit", minute: "2-digit" }),
      hour12: false,
    });
    return `${what} · ${when} · ${word(m.kind)}`;
  };

  const started = meeting ? Date.parse(meeting.started_at) : Number.NaN;
  const lastAt = Date.parse(allEvents.at(-1)?.at ?? "");
  const elapsed = isLive
    ? duration(now - started)
    : duration((replaying ? momentMs : lastAt) - started);

  const selector = (
    <label className="flex h-9 min-w-0 items-center gap-2.5 border border-[var(--r-edge)] bg-[oklch(0.16_0.017_200)] px-3 font-mono text-[12.5px] sm:h-[38px]">
      <span className="shrink-0 font-sans text-[var(--r-ink3)]">
        {t("roomMeeting")}
      </span>
      <select
        aria-label={t("roomMeeting")}
        value={selected ?? ""}
        onChange={(e) => e.target.value && select(e.target.value)}
        className="h-full min-w-0 flex-1 cursor-pointer truncate bg-transparent text-[var(--r-cy)] outline-none"
      >
        {selected === null && <option value="">—</option>}
        {sorted.map((m) => (
          <option
            key={m.meeting_id}
            value={m.meeting_id}
            className="bg-surface text-fg"
          >
            {optionLabel(m, strip)}
          </option>
        ))}
      </select>
    </label>
  );

  const liveTag = meeting && (
    <span
      data-testid="room-mode"
      className={`flex shrink-0 items-center gap-[7px] border px-2 py-1 font-mono text-[10px] tracking-[0.18em] sm:text-[11px] ${
        isLive
          ? "border-[oklch(0.82_0.15_70/0.4)] bg-[oklch(0.82_0.15_70/0.08)] text-[var(--r-amber)]"
          : "border-[var(--r-edge)] text-[var(--r-ink2)]"
      }`}
    >
      <i
        className={`size-[7px] rounded-full bg-current ${isLive ? "shadow-[0_0_8px_currentColor] motion-safe:animate-pulse" : ""}`}
      />
      {t(isLive ? "roomLiveTag" : "roomReplayTag")}
      {isLive && <span className="num">· {elapsed}</span>}
    </span>
  );

  const connection = (
    <span
      className={`flex shrink-0 items-center gap-1.5 font-mono text-xs tracking-[0.1em] ${
        connected ? "text-up" : "text-down"
      }`}
    >
      <i
        className={`size-[7px] rounded-full bg-current ${connected ? "shadow-[0_0_8px_currentColor]" : ""}`}
      />
      {connected ? t("live") : t("notConnected")}
    </span>
  );

  const buttons = (
    <>
      <HeaderButton
        label={t("history")}
        showLabel={!strip}
        onClick={() => setDrawer(drawer === "history" ? null : "history")}
      >
        <History size={15} />
      </HeaderButton>
      <HeaderButton
        label={t("roles")}
        showLabel={!strip}
        onClick={() => setDrawer(drawer === "roles" ? null : "roles")}
      >
        <Users size={15} />
      </HeaderButton>
    </>
  );

  const menuButton = (
    <HeaderButton
      label={t("meetings")}
      showLabel={false}
      onClick={() => setDrawer(drawer === "meetings" ? null : "meetings")}
    >
      <Menu size={16} />
    </HeaderButton>
  );

  const heading = (
    <h1 className="m-0 flex shrink-0 items-baseline text-base font-bold tracking-[0.12em] whitespace-nowrap text-[var(--r-ink)] sm:text-[17px]">
      {t("roomHeading")}
    </h1>
  );

  const header = strip ? (
    <div className="flex flex-col gap-2 border-b border-[var(--r-line)] px-4 pt-3 pb-2.5">
      <div className="flex items-center gap-2.5">
        {heading}
        <span className="ml-auto" />
        {liveTag}
      </div>
      <div className="flex items-center gap-2">
        {menuButton}
        <div className="min-w-0 flex-1">{selector}</div>
        {buttons}
      </div>
      <div className="num flex flex-wrap justify-between gap-x-3 gap-y-0.5 font-mono text-[11px] text-[var(--r-ink3)]">
        {summary && (
          <>
            {summary.net_pnl_usd && (
              <span>
                {t("pnlPage")}{" "}
                <b className={`text-xs ${gainTone(summary.net_pnl_usd)}`}>
                  {signedMoney(summary.net_pnl_usd.split(".")[0] ?? "0")}
                </b>
              </span>
            )}
            <span>
              {t("equity")}{" "}
              <b className="text-xs text-[var(--r-ink)]">
                {compactMoney(summary.equity_usd, locale)}
              </b>
            </span>
            <span>
              {t("cash")}{" "}
              <b className="text-xs text-[var(--r-ink)]">
                {compactMoney(summary.cash_usd, locale)}
              </b>
            </span>
            <span>
              LLM{" "}
              <b className="text-xs text-[var(--r-ink)]">
                ${cents(summary.llm_cost_usd)}
              </b>
            </span>
          </>
        )}
        {connection}
      </div>
    </div>
  ) : (
    <div className="flex min-h-16 flex-wrap items-center gap-x-[18px] gap-y-2 border-b border-[var(--r-line)] bg-[oklch(0.13_0.012_210/0.7)] px-6 py-2">
      {heading}
      <div className="flex min-w-0 items-center gap-2">
        {menuButton}
        <div className="w-[min(380px,32vw)] min-w-0">{selector}</div>
      </div>
      {liveTag}
      <div className="ml-auto flex items-center gap-[22px]">
        {summary && (
          <>
            <Stat label={t("equity")} value={`$${money(summary.equity_usd)}`} />
            <Stat label={t("cash")} value={`$${money(summary.cash_usd)}`} />
            {wide && (
              <Stat
                label={t("llmCost")}
                value={`$${cents(summary.llm_cost_usd)}`}
              />
            )}
          </>
        )}
        {connection}
        {buttons}
      </div>
    </div>
  );

  const footer = meeting && (
    <div className="mx-6 mb-4 flex shrink-0 items-center justify-between gap-4 border-t border-[var(--r-line)] pt-3 font-mono text-[11px] tracking-[0.12em] text-[var(--r-ink3)]">
      <span className="num whitespace-nowrap">
        <b className="font-semibold text-[var(--r-ink2)]">
          ● {t(isLive ? "roomLiveTag" : "roomReplayTag")}
        </b>{" "}
        {t("roomClock", {
          time: new Date(
            isLive ? now : replaying ? momentMs : lastAt,
          ).toLocaleTimeString(locale, {
            hour12: false,
          }),
        })}
      </span>
      <span className="num whitespace-nowrap">
        {t(isLive || replaying ? "roomElapsed" : "roomDuration")}{" "}
        <b className="font-semibold text-[var(--r-ink2)]">{elapsed}</b>
      </span>
      {!isLive && allEvents.length > 0 && (
        <input
          type="range"
          data-testid="room-replay"
          aria-label={t("roomReplayAt")}
          min={1}
          max={allEvents.length}
          value={cursor ?? allEvents.length}
          onChange={(e) => {
            const v = Number(e.target.value);
            setCursor(v >= allEvents.length ? null : v);
          }}
          className="min-w-16 flex-1 accent-[var(--r-cy)]"
        />
      )}
      <span className="num whitespace-nowrap">
        {t("roomEvents")}{" "}
        <b className="font-semibold text-[var(--r-ink2)]">
          {replaying ? `${events.length} / ${allEvents.length}` : events.length}
        </b>
      </span>
      {openMind && (
        <button
          type="button"
          onClick={openMind}
          className="whitespace-nowrap hover:text-[var(--r-cy)]"
        >
          {t("roomOpenSphere")}
        </button>
      )}
    </div>
  );

  const waitingChip = meeting && state.waiting.length > 0 && (
    <button
      type="button"
      aria-expanded={showWaiting}
      onClick={() => setShowWaiting((v) => !v)}
      className="flex items-center gap-1 border border-dashed border-[oklch(0.82_0.15_70/0.5)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--r-amber)]"
    >
      {t("roomWaitingCount", { n: state.waiting.length })}
      <ChevronRight
        size={11}
        className={showWaiting ? "rotate-90" : undefined}
      />
    </button>
  );

  const stage = (
    <Stage
      title={stageTitle}
      roster={roster}
      state={state}
      counts={counts}
      ended={!asLive}
      topic={agenda.topic}
      fallbackTopic={meeting ? word(meeting.kind) : ""}
      cards={cards}
      speakerFor={speakerFor}
      roleName={roleName}
      compact={strip}
      footer={footer}
      corner={waitingChip}
    />
  );

  const waitingArea = (
    <WaitingArea
      waiting={state.waiting}
      next={state.next}
      calledAt={called}
      roleName={roleName}
      compact={strip}
    />
  );

  const transcript = (
    <section
      aria-label={t("transcript")}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="flex items-center justify-between border-b border-[var(--r-line)] px-[18px] pt-3.5 pb-3">
        <span className="radar-label">TRANSCRIPT</span>
        {meeting && (
          <span className="num font-mono text-[11px] text-[var(--r-ink3)]">
            {t("roomTranscriptCount", { n: events.length })}
            {isLive && ` · ${t("roomAutoScroll")}`}
          </span>
        )}
      </div>
      {meeting && !isLive && (
        <p
          title={t("replayNotice", { status: word(meeting.status) })}
          className={`border-b border-[var(--r-line)] px-[18px] py-1.5 text-[11.5px] text-[var(--r-ink3)] ${strip ? "truncate" : ""}`}
        >
          {t("replayNotice", { status: word(meeting.status) })}
        </p>
      )}
      <div
        ref={transcriptScroll}
        data-part="transcript-scroll"
        className="min-h-0 flex-1 overflow-y-auto"
      >
        {selected ? (
          <ChatPanel
            scrollRef={transcriptScroll}
            events={events}
            roles={roles}
            isLive={isLive}
            follow={replaying}
            nowSeq={speech?.seq ?? null}
            onMention={mention}
            onConfirm={confirmChange}
          />
        ) : (
          <div className="flex flex-col items-center px-5 pt-8 text-center">
            <span className="mb-4 flex h-14 w-14 items-center justify-center border border-[var(--r-edge)] text-[var(--r-cy)]">
              <MessagesSquare size={26} />
            </span>
            <h2 className="text-base font-semibold text-[var(--r-ink)]">
              {t("emptyTitle")}
            </h2>
            <p className="mt-1 text-sm text-[var(--r-ink2)]">
              {t("pickMeeting")}
            </p>
            <div className="mt-6 w-full space-y-2 text-left">
              {room.managerAnswers.map((answer) => (
                <p
                  key={answer.id}
                  className="rise radar-card p-3.5 text-sm leading-relaxed text-[var(--r-ink)]"
                >
                  {answer.text}
                </p>
              ))}
            </div>
          </div>
        )}
        {room.errors.slice(-3).map((error) => (
          <p key={error.id} className="px-5 text-xs text-down">
            {error.text}
          </p>
        ))}
      </div>
      <MessageInput
        roles={roles?.roles ?? []}
        disabled={!connected}
        placeholder={
          isLive
            ? t("placeholderLive")
            : selected
              ? t("placeholderReplay")
              : t("placeholderIdle")
        }
        onSend={sendText}
        insert={insert}
      />
    </section>
  );

  const onAir = strip && state.speaker && state.bubble && (
    <p
      data-part="bubble"
      className="flex shrink-0 items-baseline gap-2 border-t border-[var(--r-line)] bg-[linear-gradient(90deg,oklch(0.82_0.15_70/0.1),transparent_70%)] px-4 py-1.5 text-xs"
    >
      <span className="radar-label shrink-0 text-[var(--r-amber)]">
        {t("roomOnAir")}
      </span>
      <b className="shrink-0 text-[var(--r-amber)]">
        {roleName(state.speaker)}
      </b>
      <span className="min-w-0 truncate text-[var(--r-ink2)]">
        {state.bubble}
      </span>
    </p>
  );

  return (
    <div className="radar-page theme-dark flex h-full flex-col">
      {header}
      {onNavigate && (
        <GrowthBanner pending={pending} onOpen={() => onNavigate("growth")} />
      )}
      <QuietBanner today={today} />
      {isStale && (
        <p className="bg-warn/10 px-4 py-1 text-xs text-warn">
          {t("staleData")}
        </p>
      )}
      <div className="flex min-h-0 flex-1">
        <Drawer
          open={drawer === "meetings"}
          side="left"
          title={t("meetings")}
          onClose={closeDrawer}
          overlay
        >
          <div className="flex h-full flex-col overflow-y-auto">
            <WatchlistPanel
              list={watchlist}
              onStart={startMeeting}
              onSeed={() => changeList(api.seedWatchlist)}
              onUndo={(id) => changeList(() => api.undoChange(id))}
            />
            <h2 className="px-5 pt-2 pb-1.5 text-[11px] font-semibold tracking-wide text-subtle uppercase">
              {t("todayNewYork")}
            </h2>
            {split.today.length === 0 && (
              <p className="px-5 py-2 text-xs text-subtle">
                {t("noMeetingsToday")}
              </p>
            )}
            <MeetingList
              meetings={split.today}
              selected={selected}
              onSelect={select}
            />
          </div>
        </Drawer>
        <Drawer
          open={drawer === "history"}
          side="left"
          title={t("history")}
          onClose={closeDrawer}
          overlay
        >
          <HistoryPanel
            days={split.earlier}
            selected={selected}
            onSelect={select}
          />
        </Drawer>
        {strip ? (
          <main
            data-layout="strip"
            className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
          >
            {stage}
            {showWaiting && (
              <div className="shrink-0 border-t border-[var(--r-line)]">
                {waitingArea}
              </div>
            )}
            {onAir}
            {agenda.steps.length > 0 && meeting && (
              <AgendaStrip steps={agenda.steps} topic={agenda.topic} />
            )}
            {transcript}
          </main>
        ) : (
          <main
            data-layout={wide ? "wide" : "medium"}
            className={`grid min-h-0 min-w-0 flex-1 grid-rows-[minmax(0,1fr)] overflow-hidden ${
              wide
                ? "grid-cols-[268px_minmax(0,1fr)_420px]"
                : "grid-cols-[220px_minmax(0,1fr)_340px]"
            }`}
          >
            <div className="flex min-h-0 flex-col gap-[26px] overflow-y-auto border-r border-[var(--r-line)] bg-[oklch(0.13_0.012_210/0.55)] px-5 py-5">
              {meeting && (
                <Agenda
                  steps={agenda.steps}
                  topic={agenda.topic}
                  symbolCount={agenda.symbolCount}
                />
              )}
              {waitingArea}
              <ZoneLegend />
            </div>
            <div className="min-h-0 min-w-0">{stage}</div>
            <div className="flex min-h-0 min-w-0 flex-col border-l border-[var(--r-line)] bg-[oklch(0.13_0.012_210/0.75)]">
              {transcript}
            </div>
          </main>
        )}
        <Drawer
          open={drawer === "roles"}
          side="right"
          title={t("roles")}
          onClose={closeDrawer}
          overlay
        >
          <RolePanel
            roles={roles}
            meetingKind={meeting?.kind ?? null}
            speaking={speaking}
            onMention={mention}
          />
        </Drawer>
      </div>
    </div>
  );
}
