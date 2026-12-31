import type { Event, ServerMessage } from "../api/types.gen";

export interface RoomState {
  /** Events per meeting, sorted by sequence number, without duplicates. */
  events: Record<string, Event[]>;
  running: string[];
  managerAnswers: Note[];
  errors: Note[];
}

/** A line shown once; ids keep React keys stable as the list grows. */
export interface Note {
  id: number;
  text: string;
}

export const emptyRoom: RoomState = {
  events: {},
  running: [],
  managerAnswers: [],
  errors: [],
};

export function mergeEvents(
  existing: readonly Event[],
  incoming: readonly Event[],
): Event[] {
  const bySeq = new Map<number, Event>();
  for (const event of existing) bySeq.set(event.seq, event);
  for (const event of incoming) bySeq.set(event.seq, event);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function lastSeq(events: readonly Event[]): number {
  return events.reduce((highest, event) => Math.max(highest, event.seq), 0);
}

/** True when some sequence number is missing, i.e. a catch-up is needed. */
export function hasGap(events: readonly Event[]): boolean {
  return events.some((event, index) => event.seq !== index + 1);
}

function withEvents(
  state: RoomState,
  meetingId: string,
  incoming: readonly Event[],
): RoomState {
  return {
    ...state,
    events: {
      ...state.events,
      [meetingId]: mergeEvents(state.events[meetingId] ?? [], incoming),
    },
  };
}

export function applyServerMessage(
  state: RoomState,
  message: ServerMessage,
): RoomState {
  switch (message.type) {
    case "snapshot":
      return {
        ...state,
        running: message.running.map((meeting) => meeting.meeting_id),
      };
    case "event":
      return withEvents(state, message.event.meeting_id, [message.event]);
    case "catch_up":
      return withEvents(state, message.meeting_id, message.events);
    case "manager_answer":
      return {
        ...state,
        managerAnswers: [
          ...state.managerAnswers,
          { id: state.managerAnswers.length + 1, text: message.answer },
        ],
      };
    case "error":
      return {
        ...state,
        errors: [
          ...state.errors,
          { id: state.errors.length + 1, text: message.message },
        ],
      };
  }
}
