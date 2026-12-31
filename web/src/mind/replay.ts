import type { Event } from "../api/types.gen";

/** How far a replay has got: the first `cursor` of `total` events show. */
export interface Replay {
  cursor: number;
  total: number;
  playing: boolean;
}

export type ReplayAction =
  /** A meeting was opened (or its history loaded): show all of it, still. */
  | { type: "open"; total: number }
  /** More events arrived. At the end the view follows them; mid-replay it
   * keeps its place. */
  | { type: "grow"; total: number }
  | { type: "play" }
  | { type: "pause" }
  | { type: "restart" }
  | { type: "tick" }
  | { type: "seek"; cursor: number };

export const closedReplay: Replay = { cursor: 0, total: 0, playing: false };

export function replayReducer(state: Replay, action: ReplayAction): Replay {
  switch (action.type) {
    case "open":
      return { cursor: action.total, total: action.total, playing: false };
    case "grow": {
      const following = state.cursor >= state.total;
      return {
        ...state,
        total: action.total,
        cursor: following ? action.total : Math.min(state.cursor, action.total),
      };
    }
    case "play":
      if (state.total === 0) return state;
      // Play at the end starts over: there is nothing left to play.
      return {
        ...state,
        cursor: state.cursor >= state.total ? 0 : state.cursor,
        playing: true,
      };
    case "pause":
      return { ...state, playing: false };
    case "restart":
      return { ...state, cursor: 0, playing: state.total > 0 };
    case "tick": {
      if (!state.playing) return state;
      const cursor = Math.min(state.total, state.cursor + 1);
      return { ...state, cursor, playing: cursor < state.total };
    }
    case "seek":
      return {
        ...state,
        cursor: Math.max(0, Math.min(state.total, Math.round(action.cursor))),
        playing: false,
      };
  }
}

/** True when the view shows every event there is (a live view follows). */
export function atEnd(state: Replay): boolean {
  return state.cursor >= state.total;
}

/** How long the replay lingers after showing `event`, in ms: long enough to
 * read a speech, quick through tool traffic. */
export function stepDelay(event: Event | undefined): number {
  switch (event?.type) {
    case "speech":
    case "decision":
      return 1400;
    case "tool_call":
    case "tool_result":
      return 260;
    case "status":
    case "data_status":
      return 600;
    default:
      return 450;
  }
}
