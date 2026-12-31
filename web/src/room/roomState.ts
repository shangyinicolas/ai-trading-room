import type { Event } from "../api/types.gen";

export type StageState = "done" | "now" | "todo" | "skipped";

export interface RoomPresence {
  inRoom: string[];
  waiting: string[];
  /** Optional: the stage each waiting (bench) role is called in at. */
  benchStage?: Record<string, string>;
}

export interface RoomState {
  seated: string[];
  waiting: string[];
  next: string | null;
  speaker: string | null;
  bubble: string | null;
  stages: { stage: string; state: StageState; at: string | null }[];
}

const BUBBLE_MAX = 60;

function speechText(e: Event): string {
  const claims = e.content.claims;
  if (Array.isArray(claims) && claims.length > 0) {
    const joined = claims
      .map((c) => (c as { text?: unknown }).text)
      .filter((x): x is string => typeof x === "string")
      .join(" ");
    if (joined) return joined;
  }
  return typeof e.content.text === "string" ? e.content.text : "";
}

function truncate(s: string): string {
  const flat = s.replace(/\s+/g, " ").trim();
  const chars = Array.from(flat);
  return chars.length > BUBBLE_MAX
    ? `${chars.slice(0, BUBBLE_MAX - 1).join("")}…`
    : flat;
}

/** The room as the stage draws it. Stages repeat for every symbol, so the
 * agenda shows the current symbol's stages (the symbol of the latest STATUS
 * event). With `stageOrder`, stages not yet reached for it are "todo";
 * without, they are absent. The speaker is the sender of the latest speech
 * after the latest STATUS event, if it is one of the roles attending that
 * stage or the manager; nobody has spoken yet means null. `live: false` (a
 * past meeting) gives no speaker and marks every stage done. */
export function roomState(
  events: Event[],
  presence: RoomPresence,
  opts: { live?: boolean; stageOrder?: string[] } = {},
): RoomState {
  const live = opts.live ?? true;
  let lastStatus: Event | undefined;
  for (const e of events) {
    if (e.type === "status" && typeof e.content.stage === "string")
      lastStatus = e;
  }
  const symbol = lastStatus?.symbol ?? null;
  const order: string[] = [];
  const info = new Map<string, { at: string; skipped: boolean }>();
  for (const e of events) {
    if (e.type !== "status" || typeof e.content.stage !== "string") continue;
    if ((e.symbol ?? null) !== symbol) continue;
    const stage = e.content.stage;
    const entry = info.get(stage);
    if (!entry) order.push(stage);
    // A later status for the same stage replaces an earlier one.
    info.set(stage, {
      at: entry?.at ?? e.at,
      skipped: !!e.content.skipped,
    });
  }
  const current = lastStatus ? String(lastStatus.content.stage) : null;
  const listed = [...(opts.stageOrder ?? [])];
  for (const stage of order) if (!listed.includes(stage)) listed.push(stage);
  const stages = listed.map((stage) => {
    const entry = info.get(stage);
    if (!entry) {
      return { stage, state: (live ? "todo" : "done") as StageState, at: null };
    }
    const state: StageState = entry.skipped
      ? "skipped"
      : live && stage === current
        ? "now"
        : "done";
    return { stage, state, at: entry.at };
  });

  const started = new Set(order);
  const benchStage = presence.benchStage ?? {};
  const next =
    presence.waiting.find((id) => {
      const stage = benchStage[id];
      return stage !== undefined && !started.has(stage);
    }) ??
    presence.waiting[0] ??
    null;

  let speaker: string | null = null;
  let bubble: string | null = null;
  if (live && lastStatus) {
    const attending = lastStatus.content.roles;
    const allowed = new Set(
      Array.isArray(attending) ? attending.map(String) : [],
    );
    allowed.add("manager");
    for (let i = events.length - 1; i >= 0; i--) {
      const e = events[i];
      if (!e || e.seq <= lastStatus.seq) break;
      if (e.type === "speech" && allowed.has(e.sender)) {
        speaker = e.sender;
        bubble = truncate(speechText(e)) || null;
        break;
      }
    }
  }
  return {
    seated: presence.inRoom,
    waiting: presence.waiting,
    next,
    speaker,
    bubble,
    stages,
  };
}
