import { Pause, Play, Radio } from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { api, isLoggedOut } from "../api/client";
import type { Event, MeetingOut, RolesOut } from "../api/types.gen";
import { percent } from "../components/format";
import { currentSpeech, TranscriptPanel } from "../components/TranscriptPanel";
import { type Key, useI18n } from "../i18n";
import { atEnd, closedReplay, replayReducer, stepDelay } from "../mind/replay";
import { clock } from "../mind/SidePanel";
import {
  defaultMeeting,
  PanelTabs,
  shortName,
  shortSource,
  useSize,
} from "../mind/SpherePage";
import { MEDIUM, useMedia } from "../room/useMedia";
import { useMeetingSocket } from "../state/useMeetingSocket";
import { ReplayBar } from "./ReplayBar";
import { River, TONE_COLOUR } from "./River";
import { RiverCard } from "./RiverCard";
import { type LayoutNodeIn, riverLayout } from "./riverLayout";
import {
  DECISION_COLUMN,
  defaultSymbol,
  eventSegments,
  type RiverModel,
  ratingTone,
  riverModel,
  riverSymbols,
  SEGMENTS,
  type Stance,
  symbolEvents,
} from "./riverModel";

const NO_EVENTS: Event[] = [];

const COLUMN_KEY: Key[] = [
  "riverColSources",
  "riverColAnalysts",
  "riverColResearch",
  "riverColTrading",
  "riverColRisk",
  "riverColPortfolio",
  "riverColDecision",
];

const SEGMENT_KEY: Record<(typeof SEGMENTS)[number], Key> = {
  analysis: "phaseAnalysis",
  research: "phaseResearch",
  trading: "phaseTrading",
  risk: "phaseRisk",
  portfolio: "riverSegPortfolio",
  decision: "phaseDecision",
};

const CARD_LOOK: Record<Stance, { bg: string; edge: string; key: string }> = {
  bullish: {
    bg: "linear-gradient(160deg,#1b2a22,#121815)",
    edge: "#2c4a3a",
    key: "#7fbf9a",
  },
  bearish: {
    bg: "linear-gradient(160deg,#2c1c1b,#171212)",
    edge: "#4d2f2c",
    key: "#d9938b",
  },
  neutral: {
    bg: "linear-gradient(160deg,#211f26,#151419)",
    edge: "#36323d",
    key: "#a9a4b2",
  },
};

/** The stance bar under a decision: every claim on the symbol by stance. */
function StanceBar({
  model,
  extra,
}: {
  model: RiverModel;
  /** A last item on the count line (the order, on a phone). */
  extra?: string;
}) {
  const { t } = useI18n();
  const { bullish, bearish, neutral } = model.totals;
  if (bullish + bearish + neutral === 0) return null;
  return (
    <>
      <div
        className={`${extra === undefined ? "mt-4" : "mt-2.5"} mb-1.5 flex h-1.5 gap-0.5 overflow-hidden rounded-full`}
      >
        {(["bullish", "bearish", "neutral"] as const).map((s) =>
          model.totals[s] > 0 ? (
            <div
              key={s}
              style={{ flex: model.totals[s], background: TONE_COLOUR[s] }}
            />
          ) : null,
        )}
      </div>
      <div className="flex justify-between gap-2 font-mono text-xs text-[var(--v-ink2)]">
        <span style={{ color: TONE_COLOUR.bullish }}>
          {t("stanceShortBullish")} {bullish}
        </span>
        <span style={{ color: TONE_COLOUR.bearish }}>
          {t("stanceShortBearish")} {bearish}
        </span>
        <span>
          {t("stanceShortNeutral")} {neutral}
        </span>
        {extra && <span>{extra}</span>}
      </div>
    </>
  );
}

/** The opinion river: one symbol of a meeting as a flow from the
 * data sources through each stage into the decision. It grows live and
 * replays a past meeting stage by stage. */
export function RiverPage({ onLoggedOut }: { onLoggedOut: () => void }) {
  const { t, word, locale } = useI18n();
  const wide = useMedia(MEDIUM);
  const { room, ingest } = useMeetingSocket();
  const [meetings, setMeetings] = useState<MeetingOut[] | null>(null);
  const [roles, setRoles] = useState<RolesOut | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [tab, setTab] = useState<"detail" | "transcript">("transcript");
  const [roleFilter, setRoleFilter] = useState<string | null>(null);
  const [replay, dispatch] = useReducer(replayReducer, closedReplay);
  const [stageRef, stage] = useSize<HTMLElement>();
  const [footRef, foot] = useSize<HTMLDivElement>();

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
    const timer = setInterval(load, 15_000);
    return () => clearInterval(timer);
  }, [fail]);

  useEffect(() => {
    if (selected !== null || meetings === null) return;
    setSelected(defaultMeeting(meetings, room.running));
  }, [meetings, room.running, selected]);

  useEffect(() => {
    if (selected === null) return;
    void api
      .events(selected)
      .then(
        (events) => ingest({ type: "catch_up", meeting_id: selected, events }),
        fail,
      );
  }, [selected, ingest, fail]);

  const meeting = meetings?.find((m) => m.meeting_id === selected) ?? null;
  const isLive =
    meeting !== null &&
    (meeting.status === "running" || room.running.includes(meeting.meeting_id));
  const events = (selected ? room.events[selected] : undefined) ?? NO_EVENTS;
  const symbols = useMemo(() => riverSymbols(events), [events]);
  const symbol =
    chosen && symbols.includes(chosen) ? chosen : defaultSymbol(events, isLive);
  const own = useMemo(
    () => (symbol ? symbolEvents(events, symbol) : NO_EVENTS),
    [events, symbol],
  );

  // A symbol opens complete and still; later events grow it.
  const openedFor = useRef<string | null>(null);
  useEffect(() => {
    const key = `${selected}|${symbol}`;
    if (openedFor.current === key) {
      dispatch({ type: "grow", total: own.length });
      return;
    }
    openedFor.current = key;
    dispatch({ type: "open", total: own.length });
    setPicked(null);
  }, [selected, symbol, own.length]);

  const delay = stepDelay(own[replay.cursor - 1]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each step waits anew, even when two steps have the same delay
  useEffect(() => {
    if (!replay.playing) return;
    const timer = setTimeout(() => dispatch({ type: "tick" }), delay);
    return () => clearTimeout(timer);
  }, [replay.playing, replay.cursor, delay]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPicked(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const following = atEnd(replay);
  const shown = useMemo(
    () => (following ? own : own.slice(0, replay.cursor)),
    [own, following, replay.cursor],
  );
  // The whole meeting as of the shown moment, for the transcript: the
  // cursor counts this symbol's events only.
  const upTo = following ? null : (shown.at(-1)?.seq ?? 0);
  const spoken = useMemo(
    () => (upTo === null ? events : events.filter((e) => e.seq <= upTo)),
    [events, upTo],
  );
  const nowSeq = useMemo(
    () => (isLive || !following ? currentSpeech(spoken) : null),
    [isLive, following, spoken],
  );

  // A picked bar opens its details, and a picked role filters the
  // transcript; nothing picked shows the transcript.
  useEffect(() => {
    setTab(picked ? "detail" : "transcript");
    setRoleFilter(picked?.startsWith("role:") ? picked.slice(5) : null);
  }, [picked]);
  const model = useMemo(
    () => (symbol ? riverModel(shown, symbol) : null),
    [shown, symbol],
  );

  const names = useMemo(
    () => new Map(roles?.roles.map((r) => [r.id, r.display_name]) ?? []),
    [roles],
  );
  const roleName = useCallback(
    (id: string) => word(id, names.get(id) ?? id),
    [word, names],
  );
  const nodeName = useCallback(
    (id: string) => {
      if (id === "decision") return t("radarDecision");
      const node = model?.nodes.find((n) => n.id === id);
      if (node?.source) return node.source;
      if (node?.roleId) return roleName(node.roleId);
      return id;
    },
    [model, roleName, t],
  );
  const rating = useCallback(
    (roleId: string) => {
      let last = "";
      for (const e of shown)
        if (
          e.type === "decision" &&
          e.sender === roleId &&
          typeof e.content.rating === "string"
        )
          last = e.content.rating;
      return last ? word(last) : "";
    },
    [shown, word],
  );

  const vertical = !wide;
  const layout = useMemo(() => {
    if (!model || stage.width <= 0) return null;
    const nodes: LayoutNodeIn[] = model.nodes.map((n) => {
      const count = n.value > 0 ? ` ${n.value}` : "";
      if (n.kind === "decision")
        return { id: n.id, column: n.column, value: 1, labels: [], card: true };
      if (n.kind === "source") {
        const full = n.source ?? n.id;
        return {
          id: n.id,
          column: n.column,
          value: n.value,
          labels: [`${full}${count}`, `${shortSource(full)}${count}`],
          mono: true,
        };
      }
      const full = roleName(n.roleId ?? "");
      return {
        id: n.id,
        column: n.column,
        value: n.value,
        labels: [`${full}${count}`, `${shortName(full)}${count}`],
      };
    });
    return riverLayout(nodes, model.links, {
      width: stage.width,
      height: vertical ? 0 : stage.height,
      vertical,
    });
  }, [model, stage.width, stage.height, vertical, roleName]);

  const segments = useMemo(() => eventSegments(own), [own]);
  const segmentLabels = SEGMENTS.map((s) => t(SEGMENT_KEY[s]));
  const skippedSegments = (model?.skipped ?? []).map((c) => c - 1);
  const bounds = useMemo(() => {
    if (wide && layout) return layout.columns.slice(0, DECISION_COLUMN + 1);
    const a = 66;
    const b = Math.max(a + 10, foot.width - 16);
    return Array.from(
      { length: SEGMENTS.length + 1 },
      (_, i) => a + ((b - a) * i) / SEGMENTS.length,
    );
  }, [wide, layout, foot.width]);
  const currentSegment =
    replay.cursor > 0 ? (segments[replay.cursor - 1] ?? 0) : 0;
  const counter = wide
    ? `${replay.cursor} / ${replay.total}`
    : `${replay.cursor} / ${replay.total} · ${segmentLabels[currentSegment] ?? ""}`;

  const sideRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!wide && picked) sideRef.current?.scrollIntoView?.({ block: "start" });
  }, [wide, picked]);
  const pickedNode =
    (picked && model?.nodes.find((n) => n.id === picked)) || null;

  const sorted = useMemo(
    () =>
      [...(meetings ?? [])].sort(
        (a, b) => Date.parse(b.started_at) - Date.parse(a.started_at),
      ),
    [meetings],
  );
  const optionLabel = (m: MeetingOut) => {
    const when = new Date(m.started_at).toLocaleString(locale, {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    const live =
      m.status === "running" || room.running.includes(m.meeting_id)
        ? ` · ${t("sphereLive")}`
        : "";
    return `${when} · ${word(m.kind)} · ${m.symbols.length}${live}`;
  };
  const decisionTone = new Map<string, Stance>();
  for (const e of events)
    if (e.type === "decision" && e.symbol)
      decisionTone.set(
        e.symbol,
        ratingTone(
          typeof e.content.rating === "string" ? e.content.rating : "",
        ),
      );

  const decision = model?.decision ?? null;
  const look = CARD_LOOK[decision?.tone ?? "neutral"];
  const verdict = decision
    ? `${word(decision.rating)}${decision.weight ? ` · ${percent(decision.weight)}` : ""}`
    : "";
  const card =
    model && decision ? (
      <div
        data-testid="river-decision"
        className={`h-full rounded-[18px] border shadow-[0_20px_60px_#0008] ${
          vertical ? "px-4 py-3" : "px-5 py-[18px]"
        }`}
        style={{ background: look.bg, borderColor: look.edge }}
      >
        {vertical ? (
          <>
            <div className="flex items-baseline gap-3">
              <span className="text-[28px] leading-none font-extrabold">
                {model.symbol}
              </span>
              <span
                className="text-base font-bold"
                style={{ color: TONE_COLOUR[decision.tone] }}
              >
                {verdict}
              </span>
              <span
                className="ml-auto font-mono text-[11px] tracking-[0.15em]"
                style={{ color: look.key }}
              >
                {t("radarDecision")}
              </span>
            </div>
            <StanceBar
              model={model}
              extra={
                model.order
                  ? `${t("riverExecution")} ${word(model.order.status)}`
                  : ""
              }
            />
          </>
        ) : (
          <>
            <p
              className="font-mono text-[11px] font-semibold tracking-[0.2em]"
              style={{ color: look.key }}
            >
              {t("radarDecision")}
            </p>
            <p className="mt-1.5 text-[40px] leading-none font-extrabold">
              {model.symbol}
            </p>
            <p
              className="mt-2 text-xl font-bold"
              style={{ color: TONE_COLOUR[decision.tone] }}
            >
              {verdict}
            </p>
            <StanceBar model={model} />
            {model.order && (
              <p className="mt-3.5 border-t border-white/10 pt-3 text-[12.5px] leading-relaxed text-[var(--v-ink2)]">
                <b className="text-[var(--v-ink)]">{t("riverExecution")}</b>{" "}
                {word(model.order.status)}
              </p>
            )}
          </>
        )}
      </div>
    ) : null;

  const transcript = (className: string, titled = true) => (
    <TranscriptPanel
      events={spoken}
      roles={roles}
      isLive={isLive}
      follow={replay.playing || isLive || following}
      nowSeq={nowSeq}
      role={roleFilter}
      symbol={symbol}
      roleName={roleName}
      onClearRole={() => setRoleFilter(null)}
      className={className}
      titled={titled}
    />
  );

  const side =
    model && pickedNode ? (
      <RiverCard
        node={pickedNode}
        model={model}
        events={shown}
        name={nodeName}
        rating={rating}
        timeOf={(iso) => clock(iso, locale)}
        onPick={setPicked}
        onClose={() => setPicked(null)}
      />
    ) : null;

  return (
    <div
      data-testid="river-page"
      className="river-page theme-dark flex h-full min-h-0 flex-col overflow-y-auto lg:overflow-hidden"
    >
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3 px-4 pt-4 lg:px-7 lg:pt-5">
        <h1 className="text-xl font-bold tracking-[0.02em] lg:text-2xl">
          {t("riverHeading")}
        </h1>
        <span className="pb-0.5 text-[13px] text-[var(--v-ink3)] lg:pb-1">
          {t("riverSub")}
        </span>
        {sorted.length > 0 && (
          <label className="flex h-11 w-full min-w-0 items-center gap-2.5 rounded-full border border-[var(--v-edge)] px-4 text-[13px] text-[var(--v-ink2)] lg:ml-auto lg:h-10 lg:w-auto">
            <span className="shrink-0">{t("sphereMeeting")}</span>
            <select
              value={selected ?? ""}
              onChange={(e) => {
                setSelected(e.target.value || null);
                setChosen(null);
              }}
              className="h-full min-w-0 flex-1 truncate bg-transparent font-medium text-[var(--v-ink)] outline-none lg:max-w-[300px]"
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
      </div>

      {symbols.length > 1 && (
        <fieldset className="flex shrink-0 gap-1.5 overflow-x-auto px-4 pt-3 pb-1 lg:px-7">
          <legend className="sr-only">{t("riverSymbols")}</legend>
          {symbols.map((s) => {
            const tone = decisionTone.get(s);
            const on = s === symbol;
            return (
              <button
                key={s}
                type="button"
                aria-pressed={on}
                onClick={() => setChosen(s)}
                className={`flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3 font-mono text-xs transition-colors ${
                  on
                    ? "border-[var(--v-ink2)] bg-white/10 text-[var(--v-ink)]"
                    : "border-[var(--v-edge)] text-[var(--v-ink3)] hover:text-[var(--v-ink)]"
                }`}
              >
                {tone && (
                  <i
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ background: TONE_COLOUR[tone] }}
                  />
                )}
                {s}
              </button>
            );
          })}
        </fieldset>
      )}

      <div className="flex min-h-0 shrink-0 lg:flex-1">
        <section
          ref={stageRef}
          aria-label={t("riverHeading")}
          data-testid="river-stage"
          className="relative min-h-[200px] min-w-0 flex-1 overflow-x-auto lg:overflow-auto"
        >
          {model && layout && (
            <River
              model={model}
              layout={layout}
              vertical={vertical}
              picked={pickedNode ? pickedNode.id : null}
              onPick={setPicked}
              columnNames={COLUMN_KEY.map((k) => t(k))}
              columnShort={[
                t("riverShortSources"),
                ...SEGMENTS.map((s) =>
                  t(s === "portfolio" ? "riverShortPortfolio" : SEGMENT_KEY[s]),
                ),
              ]}
              moderatorName={t("riverModerator")}
              moderatorLine={t("riverModeratorLine", {
                n: model.moderator.speeches,
              })}
              orderHint={t("riverOrderHint")}
              skippedWord={t("riverSkipped")}
              ariaLabel={t("riverCanvasLabel")}
              card={card}
            />
          )}
          {meetings !== null && sorted.length === 0 && (
            <p className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-[var(--v-ink2)]">
              {t("sphereNoMeetings")}
            </p>
          )}
          {selected !== null && events.length > 0 && !symbol && (
            <p className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-[var(--v-ink2)]">
              {t("riverNoEvents")}
            </p>
          )}
        </section>
        {wide && selected !== null && (
          <aside className="my-3 mr-6 flex w-[380px] shrink-0 flex-col overflow-hidden rounded-2xl border border-[#2c2933] bg-[#16151aee]">
            <PanelTabs
              tabs={[
                ["detail", t("riverTabDetail")],
                ["transcript", t("transcriptTitle")],
              ]}
              value={tab}
              onChange={setTab}
              label={t("transcriptTabs")}
              className="gap-1 border-b border-[var(--v-edge)] px-3 pt-2"
              tabClass={(on) =>
                `-mb-px flex h-10 items-center border-b-2 px-3 text-[13px] font-semibold transition-colors ${
                  on
                    ? "border-[var(--v-ink)] text-[var(--v-ink)]"
                    : "border-transparent text-[var(--v-ink3)] hover:text-[var(--v-ink)]"
                }`
              }
            />
            {tab === "detail" ? (
              <div className="min-h-0 flex-1 overflow-y-auto p-5">
                {side ?? (
                  <p className="text-[13px] leading-relaxed text-[var(--v-ink2)]">
                    {t("riverDetailEmpty")}
                  </p>
                )}
              </div>
            ) : (
              transcript("flex-1", false)
            )}
          </aside>
        )}
      </div>

      {!wide && side && (
        <div ref={sideRef} className="scroll-mt-2 px-4 pt-2 pb-6">
          {side}
        </div>
      )}
      {model && (
        <p className="shrink-0 px-4 pb-2 text-[11px] leading-snug text-[var(--v-ink3)] lg:px-7">
          {t("riverNote")}
          {wide && <span className="ml-3">{t("riverHint")}</span>}
        </p>
      )}
      {!wide && selected !== null && (
        <div className="px-4 pt-2 pb-6">
          {transcript(
            "h-[60vh] rounded-2xl border border-[#2c2933] bg-[#16151aee]",
          )}
        </div>
      )}

      {selected !== null && (
        <footer className="sticky bottom-0 z-10 h-[62px] shrink-0 border-t border-[var(--v-line)] bg-[var(--v-bg)] lg:h-[70px]">
          <div ref={footRef} className="absolute inset-0">
            {foot.width > 0 && (
              <ReplayBar
                segments={segments}
                cursor={replay.cursor}
                bounds={bounds}
                width={foot.width}
                height={foot.height}
                labels={segmentLabels}
                skipped={skippedSegments}
                counter={counter}
                onSeek={(cursor) => dispatch({ type: "seek", cursor })}
                sliderLabel={t("replayPosition")}
                compact={!wide}
              />
            )}
          </div>
          <div className="pointer-events-none absolute inset-y-0 left-3 flex items-center gap-1 lg:left-4">
            <button
              type="button"
              onClick={() =>
                dispatch({ type: replay.playing ? "pause" : "play" })
              }
              disabled={replay.total === 0}
              aria-label={replay.playing ? t("replayPause") : t("replayPlay")}
              title={replay.playing ? t("replayPause") : t("replayPlay")}
              className="pointer-events-auto flex h-11 w-11 items-center justify-center rounded-full bg-[var(--v-ink)] text-[#111] transition-opacity hover:opacity-90 disabled:opacity-40"
            >
              {replay.playing ? <Pause size={16} /> : <Play size={16} />}
            </button>
          </div>
          {isLive && !following && (
            <button
              type="button"
              onClick={() => dispatch({ type: "seek", cursor: replay.total })}
              className="absolute top-1 right-4 flex h-8 items-center gap-1.5 px-2 text-xs font-medium text-up hover:bg-white/5"
            >
              <Radio size={14} />
              {t("replayFollow")}
            </button>
          )}
        </footer>
      )}
    </div>
  );
}
