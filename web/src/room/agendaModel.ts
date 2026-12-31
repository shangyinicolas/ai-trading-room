import type { Event } from "../api/types.gen";
import type { StageState } from "./roomState";

/** The synthetic step that holds every per-symbol stage. */
export const SYMBOLS_STEP = "symbols";

const MEETING_STEPS = ["manager_open", "list_review", SYMBOLS_STEP];
const CLOSE = "manager_close";
/** The weekly core ETF review: right after the opening, before the list. */
const CORE = "core_etf";

export interface Topic {
  symbol: string;
  /** 1-based position in the meeting's symbol order. */
  i: number;
  n: number;
  /** The symbol's current stage, if any. */
  stage: string | null;
}

export interface AgendaStep {
  id: string;
  state: StageState;
  at: string | null;
}

export interface MeetingAgenda {
  steps: AgendaStep[];
  topic: Topic | null;
  /** How many symbols the meeting covers, when known. */
  symbolCount: number;
}

function stageOf(e: Event): string | null {
  return e.type === "status" && typeof e.content.stage === "string"
    ? e.content.stage
    : null;
}

function stepOf(e: Event, stage: string): string {
  return e.symbol || stage === "list_round" ? SYMBOLS_STEP : stage;
}

/** The meeting as a few steps: opening, list review, the symbols one by one
 * (a single step, its detail the current symbol), closing. Other meeting-level
 * stages the server sends are listed where they happen. `live: false` marks
 * every reached step done and the rest still to come. */
export function meetingAgenda(
  events: Event[],
  opts: { live: boolean; symbols?: string[] },
): MeetingAgenda {
  const order = [...MEETING_STEPS];
  const first = new Map<string, Event>();
  const skipped = new Set<string>();
  const symbolOrder: string[] = [];
  let last: Event | null = null;
  for (const e of events) {
    const stage = stageOf(e);
    if (stage === null) continue;
    const step = stepOf(e, stage);
    if (step === CORE && !order.includes(CORE)) order.splice(1, 0, CORE);
    if (!order.includes(step) && step !== CLOSE) order.push(step);
    if (!first.has(step)) first.set(step, e);
    if (step !== SYMBOLS_STEP) {
      if (e.content.skipped) skipped.add(step);
      else skipped.delete(step);
    }
    if (e.symbol && !symbolOrder.includes(e.symbol)) symbolOrder.push(e.symbol);
    last = e;
  }
  order.push(CLOSE);
  const current = last ? stepOf(last, stageOf(last) ?? "") : null;
  const reachedIndex = current ? order.indexOf(current) : -1;
  const steps = order.map((id, k): AgendaStep => {
    const at = first.get(id)?.at ?? null;
    let state: StageState;
    if (!opts.live)
      state = at ? (skipped.has(id) ? "skipped" : "done") : "todo";
    else if (id === current) state = "now";
    else if (k < reachedIndex) state = skipped.has(id) ? "skipped" : "done";
    else state = "todo";
    return { id, state, at };
  });
  const symbolCount = Math.max(opts.symbols?.length ?? 0, symbolOrder.length);
  let topic: Topic | null = null;
  const symbol = [...events]
    .reverse()
    .find((e) => stageOf(e) && e.symbol)?.symbol;
  if (symbol) {
    const lastStage = last?.symbol === symbol ? stageOf(last) : null;
    topic = {
      symbol,
      i: symbolOrder.indexOf(symbol) + 1,
      n: symbolCount,
      stage: lastStage,
    };
  }
  return { steps, topic, symbolCount };
}
