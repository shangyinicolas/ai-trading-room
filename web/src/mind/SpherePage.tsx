import { Pause, Play, Radio, RotateCcw } from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { api, isLoggedOut } from "../api/client";
import type {
  AttendanceOut,
  Event,
  MeetingOut,
  RolesOut,
} from "../api/types.gen";
import { percent } from "../components/format";
import { currentSpeech, TranscriptPanel } from "../components/TranscriptPanel";
import { type Key, useI18n } from "../i18n";
import { meetingPresence } from "../people/presence";
import { roomState } from "../room/roomState";
import { MEDIUM, REDUCED_MOTION, useMedia } from "../room/useMedia";
import { useMeetingSocket } from "../state/useMeetingSocket";
import { buildMindGraph } from "./graph";
import { Radar, type RadarFocus } from "./Radar";
import { RankList } from "./RankList";
import {
  type Phase,
  type RadarRole,
  radarModel,
  type Sector,
  type TimelineMark,
  timelineMarks,
} from "./radarModel";
import { atEnd, closedReplay, replayReducer, stepDelay } from "./replay";
import { clock, SECTOR_KEY, SidePanel, SourceList } from "./SidePanel";
import { Timeline } from "./Timeline";

const NO_EVENTS: Event[] = [];

type Tab = "board" | "transcript";
const TAB_STORE = "ai-trader.sphere.tab";

function storedTab(): Tab {
  try {
    return localStorage.getItem(TAB_STORE) === "transcript"
      ? "transcript"
      : "board";
  } catch {
    return "board";
  }
}

/** The page grid: ranking, radar, right column. The right column widens to
 * read the transcript. */
const COLUMNS: Record<Tab, string> = {
  board: "lg:grid-cols-[260px_1fr_300px] xl:grid-cols-[300px_1fr_320px]",
  transcript: "lg:grid-cols-[240px_1fr_360px] xl:grid-cols-[280px_1fr_420px]",
};

/** Two tabs over a side column. */
export function PanelTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  className = "",
  tabClass,
}: {
  tabs: [T, string][];
  value: T;
  onChange: (tab: T) => void;
  label: string;
  className?: string;
  tabClass: (on: boolean) => string;
}) {
  return (
    <div
      role="tablist"
      aria-label={label}
      className={`flex shrink-0 ${className}`}
    >
      {tabs.map(([id, text]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={value === id}
          onClick={() => onChange(id)}
          className={tabClass(value === id)}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

const PHASE_KEY: Record<Phase, Key> = {
  open: "phaseOpen",
  analysis: "phaseAnalysis",
  research: "phaseResearch",
  trading: "phaseTrading",
  risk: "phaseRisk",
  decision: "phaseDecision",
};

/** The size of an element, following resizes. */
export function useSize<T extends HTMLElement>(): [
  (el: T | null) => void,
  { width: number; height: number },
] {
  const [size, setSize] = useState({ width: 0, height: 0 });
  const observer = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: T | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!el) return;
    const measure = () => {
      const width = Math.round(el.clientWidth);
      const height = Math.round(el.clientHeight);
      setSize((old) =>
        old.width === width && old.height === height ? old : { width, height },
      );
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    observer.current = new ResizeObserver(measure);
    observer.current.observe(el);
  }, []);
  return [ref, size];
}

/** The live meeting if there is one, else the latest. */
export function defaultMeeting(
  meetings: MeetingOut[],
  running: string[],
): string | null {
  const live = meetings.find(
    (m) => m.status === "running" || running.includes(m.meeting_id),
  );
  if (live) return live.meeting_id;
  let latest: MeetingOut | null = null;
  for (const m of meetings)
    if (!latest || Date.parse(m.started_at) > Date.parse(latest.started_at))
      latest = m;
  return latest?.meeting_id ?? null;
}

/** A role's name cut to fit a small radar: Technical Analyst to Technical,
 * Fundamentals Analyst to Fundam. */
export function shortName(full: string): string {
  const head = full.split(/[\s_]+/)[0] ?? full;
  return head.length > 10 ? `${head.slice(0, 6)}.` : head;
}

/** A source's name cut for a small dial: market-data to market. */
export function shortSource(name: string): string {
  const head = name.split(/[-_.]/)[0] ?? name;
  return head.length > 7 ? `${head.slice(0, 6)}.` : head;
}

const controlButton =
  "flex h-11 w-11 shrink-0 items-center justify-center border border-[var(--r-edge)] text-[var(--r-cy)] transition-colors hover:bg-white/5 disabled:opacity-40";

/** The full-page meeting radar for one meeting: it grows live as
 * events arrive, and replays a past meeting from its timeline. */
export function SpherePage({
  initialMeeting = null,
  onLoggedOut,
}: {
  initialMeeting?: string | null;
  onLoggedOut: () => void;
}) {
  const { t, word, locale } = useI18n();
  const reduced = useMedia(REDUCED_MOTION);
  const wide = useMedia(MEDIUM);
  const { room, ingest } = useMeetingSocket();
  const [meetings, setMeetings] = useState<MeetingOut[] | null>(null);
  const [roles, setRoles] = useState<RolesOut | null>(null);
  const [attendance, setAttendance] = useState<AttendanceOut | null>(null);
  const [selected, setSelected] = useState<string | null>(initialMeeting);
  const [picked, setPicked] = useState<string | null>(null);
  const [tab, setTabState] = useState<Tab>(storedTab);
  const [roleFilter, setRoleFilter] = useState<string | null>(null);
  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const [replay, dispatch] = useReducer(replayReducer, closedReplay);
  const [stageRef, stage] = useSize<HTMLElement>();
  const [lineRef, line] = useSize<HTMLDivElement>();

  const fail = useCallback(
    (error: unknown) => {
      if (isLoggedOut(error)) onLoggedOut();
    },
    [onLoggedOut],
  );

  useEffect(() => {
    const load = () => void api.meetings().then(setMeetings, fail);
    load();
    void api.roles().then(setRoles, fail);
    void api.attendance().then(setAttendance, fail);
    const timer = setInterval(load, 15_000);
    return () => clearInterval(timer);
  }, [fail]);

  // Nothing asked for: open the live meeting, else the latest, once.
  useEffect(() => {
    if (selected !== null || meetings === null) return;
    setSelected(defaultMeeting(meetings, room.running));
  }, [meetings, room.running, selected]);

  // Its history loads once per meeting.
  useEffect(() => {
    if (selected === null) return;
    void api
      .events(selected)
      .then(
        (events) => ingest({ type: "catch_up", meeting_id: selected, events }),
        fail,
      );
  }, [selected, ingest, fail]);

  const events = (selected ? room.events[selected] : undefined) ?? NO_EVENTS;
  // A meeting opens complete and still; later events grow it.
  const openedFor = useRef<string | null>(null);
  useEffect(() => {
    if (openedFor.current === selected) {
      dispatch({ type: "grow", total: events.length });
      return;
    }
    openedFor.current = selected;
    dispatch({ type: "open", total: events.length });
    setPicked(null);
  }, [selected, events.length]);

  // One event per step while playing; speech lingers longer.
  // Live events arriving meanwhile must not restart the wait.
  const delay = stepDelay(events[replay.cursor - 1]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each step waits anew, even when two steps have the same delay
  useEffect(() => {
    if (!replay.playing) return;
    const timer = setTimeout(() => dispatch({ type: "tick" }), delay);
    return () => clearTimeout(timer);
  }, [replay.playing, replay.cursor, delay]);

  const setTab = useCallback((next: Tab) => {
    setTabState(next);
    try {
      localStorage.setItem(TAB_STORE, next);
    } catch {
      // storage blocked: the tab lasts this visit
    }
  }, []);
  // A picked role filters the transcript; anything else picked is read on
  // the board.
  useEffect(() => {
    const role = picked?.startsWith("role:") ? picked.slice(5) : null;
    setRoleFilter(role);
    if (picked && !role) setTab("board");
  }, [picked, setTab]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPicked(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const meeting = meetings?.find((m) => m.meeting_id === selected) ?? null;
  const isLive =
    meeting !== null &&
    (meeting.status === "running" || room.running.includes(meeting.meeting_id));
  const following = atEnd(replay);
  const shown = useMemo(
    () => (following ? events : events.slice(0, replay.cursor)),
    [events, following, replay.cursor],
  );

  const kind = meeting?.kind ?? null;
  const present = useMemo(
    () => meetingPresence({ kind, roles, attendance, live: isLive, events }),
    [kind, roles, attendance, isLive, events],
  );
  const attendees = present.inRoom.join(",");
  const graph = useMemo(
    () =>
      buildMindGraph(shown, attendees ? attendees.split(",") : [], {
        results: true,
      }),
    [shown, attendees],
  );
  const model = useMemo(() => radarModel(graph, shown), [graph, shown]);
  const marks = useMemo(() => timelineMarks(events), [events]);
  // The speaker as of the shown moment; a finished meeting at rest has none.
  const speaker = useMemo(
    () =>
      isLive || !following
        ? roomState(shown, present, { live: true }).speaker
        : null,
    [isLive, following, shown, present],
  );

  const names = useMemo(
    () => new Map(roles?.roles.map((r) => [r.id, r.display_name]) ?? []),
    [roles],
  );
  const name = useCallback(
    (id: string) => word(id, names.get(id) ?? id),
    [word, names],
  );
  const radarLabel = useCallback(
    (r: RadarRole) => {
      const full = name(r.roleId);
      return wide && full.length <= 14 ? full : shortName(full);
    },
    [name, wide],
  );
  const sectorName = useCallback((s: Sector) => t(SECTOR_KEY[s]), [t]);
  const sourceName = useCallback(
    (s: string) => (wide ? s : shortSource(s)),
    [wide],
  );
  const times = useMemo(
    () => new Map(events.map((e) => [e.seq, e.at])),
    [events],
  );
  const timeOf = useCallback(
    (seq: number) => {
      const at = times.get(seq);
      return at ? clock(at, locale) : "";
    },
    [times, locale],
  );
  const markLabel = useCallback(
    (m: TimelineMark) =>
      "phase" in m.label ? t(PHASE_KEY[m.label.phase]) : m.label.symbol,
    [t],
  );

  const pickedNode = picked
    ? (graph.nodes.find((n) => n.id === picked) ?? null)
    : null;

  const focus: RadarFocus | null = useMemo(() => {
    if (!pickedNode || pickedNode.kind === "core") return null;
    const byId = new Map(graph.nodes.map((n) => [n.id, n]));
    const sourceOf = new Map<string, string>();
    for (const l of graph.links)
      if (l.kind === "from") sourceOf.set(l.source, l.target);
    const out: RadarFocus = {
      target: null,
      roles: new Set(),
      sources: new Set(),
    };
    const addRole = (roleId: string | undefined) => {
      const role = model.roles.find((r) => r.roleId === roleId);
      if (role) out.roles.add(role.id);
      return role;
    };
    if (pickedNode.kind === "role" || pickedNode.kind === "claim") {
      const role = addRole(pickedNode.roleId);
      out.target = role?.id ?? null;
      if (pickedNode.kind === "role")
        for (const id of role?.sources.keys() ?? []) out.sources.add(id);
      else
        for (const l of graph.links) {
          if (l.kind !== "cites" || l.source !== pickedNode.id) continue;
          const node = byId.get(l.target);
          const src =
            node?.kind === "result" ? sourceOf.get(node.id) : node?.id;
          if (src) out.sources.add(src);
        }
    } else {
      const src =
        pickedNode.kind === "source"
          ? pickedNode.id
          : sourceOf.get(pickedNode.id);
      if (src) {
        out.target = src;
        out.sources.add(src);
      }
      if (pickedNode.kind === "result") addRole(pickedNode.roleId);
      else
        for (const [roleId] of model.sources.find((s) => s.id === src)?.users ??
          [])
          addRole(roleId);
    }
    return out;
  }, [pickedNode, graph, model]);
  const highlight =
    focus?.target?.startsWith("role:") === true
      ? focus.target.slice("role:".length)
      : null;

  const sorted = useMemo(
    () =>
      [...(meetings ?? [])].sort(
        (a, b) => Date.parse(b.started_at) - Date.parse(a.started_at),
      ),
    [meetings],
  );
  const optionLabel = (m: MeetingOut) => {
    const live =
      m.status === "running" || room.running.includes(m.meeting_id)
        ? ` · ${t("sphereLive")}`
        : "";
    const what =
      m.symbols.length > 0
        ? `${m.symbols.slice(0, 2).join(", ")}${m.symbols.length > 2 ? ` +${m.symbols.length - 2}` : ""}`
        : word(m.kind);
    const when = new Date(m.started_at).toLocaleString(locale, {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    return `${what} · ${when} · ${word(m.kind)}${live}`;
  };

  const latest = model.latest;
  const rating = latest?.rating.toLowerCase() ?? "";
  const core = {
    top: latest?.symbol ?? model.symbol ?? (kind ? word(kind) : ""),
    bottom: latest
      ? `${word(latest.rating)}${latest.weight && wide ? ` · ${percent(latest.weight)}` : ""}`
      : t("radarDiscussing"),
    tone: (["buy", "overweight"].includes(rating)
      ? "up"
      : ["sell", "underweight"].includes(rating)
        ? "down"
        : "flat") as "up" | "down" | "flat",
  };
  const progress = replay.total > 0 ? replay.cursor / replay.total : 1;
  const lastShown = shown.at(-1);
  const select = (id: string) => setPicked((old) => (old === id ? null : id));
  const roleFocus = focus ? focus.roles : null;
  const sourceFocus = focus ? focus.sources : null;

  // Mid-replay or live: the speaker's latest speech, else (between
  // speakers) the latest one.
  const nowSeq = useMemo(
    () =>
      isLive || !following
        ? ((speaker ? currentSpeech(shown, speaker) : null) ??
          currentSpeech(shown))
        : null,
    [isLive, following, shown, speaker],
  );
  const transcript = (className: string, titled = true) => (
    <TranscriptPanel
      events={shown}
      roles={roles}
      isLive={isLive}
      follow={replay.playing || isLive || following}
      nowSeq={nowSeq}
      role={roleFilter}
      roleName={name}
      onClearRole={() => setRoleFilter(null)}
      className={className}
      titled={titled}
    />
  );
  const openTranscript = (roleId: string) => {
    setRoleFilter(roleId);
    if (wide) setTab("transcript");
    else transcriptRef.current?.scrollIntoView?.({ block: "start" });
  };
  const columns = COLUMNS[wide ? tab : "board"];

  const side = (
    <SidePanel
      model={model}
      graph={graph}
      picked={pickedNode}
      name={name}
      speaker={speaker}
      timeOf={timeOf}
      onPick={setPicked}
      onClose={() => setPicked(null)}
      focus={sourceFocus}
      onTranscript={openTranscript}
    />
  );
  const ranking = (
    <RankList
      roles={model.roles}
      name={name}
      focus={roleFocus}
      target={focus?.target ?? null}
      onSelect={select}
    />
  );

  return (
    <div className="radar-page theme-dark flex h-full min-h-0 flex-col overflow-y-auto lg:overflow-hidden">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-[var(--r-line)] px-4 py-2.5 lg:min-h-[54px] lg:px-6 lg:py-2">
        <h1 className="flex items-baseline text-base font-bold tracking-[0.12em] text-[var(--r-ink)]">
          {t("sphereHeading")}
          <span className="ml-2.5 font-mono text-[11px] font-medium tracking-[0.2em] text-[var(--r-cy2)] uppercase">
            {t("sphereSub")}
          </span>
        </h1>
        {sorted.length > 0 && (
          <label className="order-last flex h-11 w-full min-w-0 items-center gap-2 border border-[var(--r-edge)] bg-[oklch(0.15_0.015_200)] px-3 font-mono text-xs text-[var(--r-ink2)] sm:order-none sm:w-auto lg:h-10">
            <span className="shrink-0">{t("sphereMeeting")}</span>
            <select
              value={selected ?? ""}
              onChange={(e) => setSelected(e.target.value || null)}
              className="h-full min-w-0 flex-1 truncate bg-transparent text-[13px] text-[var(--r-cy)] outline-none sm:max-w-[360px]"
            >
              {sorted.map((m) => (
                <option
                  key={m.meeting_id}
                  value={m.meeting_id}
                  className="bg-surface text-fg"
                >
                  {optionLabel(m)}
                </option>
              ))}
            </select>
          </label>
        )}
        {meeting && (
          <p className="ml-auto flex items-center gap-2 font-mono text-[11px] tracking-[0.12em] text-[var(--r-ink3)]">
            <i
              className={`h-1.5 w-1.5 rounded-full ${
                isLive
                  ? "bg-up motion-safe:animate-pulse"
                  : "bg-[var(--r-cy)] shadow-[0_0_8px_var(--r-cy)]"
              }`}
            />
            <span
              data-testid="sphere-mode"
              className={isLive ? "text-up" : "text-[var(--r-ink2)]"}
            >
              {isLive ? t("sphereLive") : t("sphereReplay")}
            </span>
            <span className="hidden md:inline">
              ·{" "}
              {t("sphereStats", {
                events: replay.total,
                roles: model.roles.length,
                sources: model.sources.length,
              })}
            </span>
          </p>
        )}
      </div>

      <div className={`lg:grid lg:min-h-0 lg:flex-1 ${columns}`}>
        {wide && (
          <aside
            aria-label={t("radarRanking")}
            className="min-h-0 overflow-y-auto border-r border-[var(--r-line)] bg-[var(--r-panel)] px-5 py-4"
          >
            <p className="radar-label mb-2 flex justify-between">
              {t("radarRanking")}
              <em className="not-italic text-[var(--r-ink3)]">
                {t("radarClaimCount")}
              </em>
            </p>
            {ranking}
          </aside>
        )}

        <section
          ref={stageRef}
          aria-label={t("sphereHeading")}
          data-testid="sphere-radar"
          data-speaker={speaker ?? ""}
          className="relative h-[min(100vw,440px)] overflow-hidden lg:h-auto lg:min-h-0"
        >
          {selected !== null && stage.width > 0 && stage.height > 0 && (
            <div className="absolute inset-0">
              <Radar
                model={model}
                width={stage.width}
                height={stage.height}
                label={radarLabel}
                showCounts={wide}
                sectorName={sectorName}
                sourceName={sourceName}
                staleWord={t("sourceStale")}
                core={core}
                focus={focus}
                speaker={speaker}
                progress={progress}
                sweep={!(replay.playing && reduced)}
                onSelect={select}
                ariaLabel={t("sphereCanvasLabel")}
              />
            </div>
          )}
          {meetings !== null && sorted.length === 0 && (
            <p className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-[var(--r-ink2)]">
              {t("sphereNoMeetings")}
            </p>
          )}
          {wide && selected !== null && (
            <p className="pointer-events-none absolute bottom-3 left-4 text-xs text-[var(--r-ink3)]">
              {t("sphereHint")}
            </p>
          )}
        </section>

        {wide && (
          <aside className="flex min-h-0 flex-col border-l border-[var(--r-line)] bg-[var(--r-panel)]">
            <PanelTabs
              tabs={[
                ["board", t("sphereTabBoard")],
                ["transcript", t("transcriptTitle")],
              ]}
              value={tab}
              onChange={setTab}
              label={t("transcriptTabs")}
              className="border-b border-[var(--r-line)] px-2"
              tabClass={(on) =>
                `-mb-px flex h-11 items-center border-b-2 px-3 font-mono text-xs font-semibold tracking-[0.14em] transition-colors ${
                  on
                    ? "border-[var(--r-cy)] text-[var(--r-cy)]"
                    : "border-transparent text-[var(--r-ink3)] hover:text-[var(--r-ink)]"
                }`
              }
            />
            {tab === "board" ? (
              <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 py-4">
                {side}
              </div>
            ) : (
              transcript("flex-1", false)
            )}
          </aside>
        )}
      </div>

      {!wide && selected !== null && (
        <div className="border-t border-[var(--r-line)] px-4 pt-3 pb-4">
          <div className="mb-2 flex flex-wrap items-baseline gap-x-2.5">
            <span className="font-mono text-lg font-bold text-[var(--r-ink)]">
              {core.top}
            </span>
            <span
              className={`text-sm font-semibold ${
                core.tone === "down" ? "text-down" : "text-up"
              }`}
            >
              {core.bottom}
            </span>
            <span className="num ml-auto font-mono text-xs text-[var(--r-ink3)]">
              <b className="text-up">{model.totals.bullish}</b> /{" "}
              <b className="text-down">{model.totals.bearish}</b> /{" "}
              <b className="text-subtle">{model.totals.neutral}</b>
            </span>
          </div>
          {pickedNode && <div className="mb-5 flex flex-col">{side}</div>}
          <p className="radar-label mb-1 flex justify-between">
            {t("radarRanking")}
            <em className="not-italic text-[var(--r-ink3)]">
              {t("radarTapHint")}
            </em>
          </p>
          {ranking}
          {!pickedNode && (
            <div className="mt-5 flex flex-col">
              <SourceList model={model} focus={null} onSelect={setPicked} />
            </div>
          )}
          <div ref={transcriptRef} className="mt-6 scroll-mt-2">
            {transcript(
              "h-[60vh] border border-[var(--r-edge)] bg-[var(--r-panel)]",
            )}
          </div>
        </div>
      )}

      {selected !== null && (
        <footer
          className={`sticky bottom-0 z-10 grid h-16 shrink-0 grid-cols-[auto_1fr] border-t border-[var(--r-line)] bg-[var(--r-bg)] lg:h-[84px] ${columns}`}
        >
          <div className="flex items-center gap-1.5 pr-2 pl-3 lg:pl-5">
            <button
              type="button"
              onClick={() =>
                dispatch({ type: replay.playing ? "pause" : "play" })
              }
              disabled={replay.total === 0}
              aria-label={replay.playing ? t("replayPause") : t("replayPlay")}
              title={replay.playing ? t("replayPause") : t("replayPlay")}
              className={controlButton}
            >
              {replay.playing ? <Pause size={16} /> : <Play size={16} />}
            </button>
            <button
              type="button"
              onClick={() => dispatch({ type: "restart" })}
              disabled={replay.total === 0}
              aria-label={t("replayRestart")}
              title={t("replayRestart")}
              className={`${controlButton} border-transparent text-[var(--r-ink3)]`}
            >
              <RotateCcw size={15} />
            </button>
            {isLive && !following && (
              <button
                type="button"
                onClick={() => dispatch({ type: "seek", cursor: replay.total })}
                className="flex h-11 shrink-0 items-center gap-1.5 px-2 text-xs font-medium text-up hover:bg-white/5"
              >
                <Radio size={15} />
                <span className="hidden sm:inline">{t("replayFollow")}</span>
              </button>
            )}
          </div>
          <div ref={lineRef} className="relative min-w-0 py-2 pr-3 lg:pr-0">
            {line.width > 0 && (
              <Timeline
                events={events}
                cursor={replay.cursor}
                width={line.width - (wide ? 0 : 12)}
                height={line.height - 16}
                marks={marks}
                markLabel={markLabel}
                highlight={highlight}
                onSeek={(cursor) => dispatch({ type: "seek", cursor })}
                sliderLabel={t("replayPosition")}
                compact={!wide}
              />
            )}
          </div>
          {wide && (
            <div className="flex flex-col justify-center px-5 font-mono text-[11px] tracking-[0.12em] text-[var(--r-ink3)]">
              <span className="num">
                {t("radarClock", { n: replay.cursor, total: replay.total })}
              </span>
              <b className="num text-xl tracking-wide text-[var(--r-ink)]">
                {lastShown ? clock(lastShown.at, locale, true) : ""}
              </b>
            </div>
          )}
        </footer>
      )}
    </div>
  );
}
