import { describe, expect, it } from "vitest";
import type { Event, ServerMessage } from "../api/types.gen";
import {
  applyServerMessage,
  emptyRoom,
  hasGap,
  lastSeq,
  mergeEvents,
} from "./events";

function event(seq: number, meetingId = "m-1"): Event {
  return {
    meeting_id: meetingId,
    seq,
    at: "2026-11-18T20:00:00Z",
    sender: "manager",
    type: "speech",
    symbol: "NVDA",
    decision_id: null,
    parent_seq: null,
    content: { text: `line ${seq}` },
  };
}

describe("mergeEvents", () => {
  it("merges out-of-order events", () => {
    const merged = mergeEvents([event(1), event(3)], [event(2)]);
    expect(merged.map((e) => e.seq)).toEqual([1, 2, 3]);
  });

  it("drops duplicates", () => {
    const merged = mergeEvents([event(1), event(2)], [event(2), event(3)]);
    expect(merged.map((e) => e.seq)).toEqual([1, 2, 3]);
  });

  it("catch-up after gap yields contiguous seqs", () => {
    const beforeDisconnect = [event(1), event(2)];
    const liveAfterReconnect = [event(6)];
    const withLive = mergeEvents(beforeDisconnect, liveAfterReconnect);
    expect(hasGap(withLive)).toBe(true);
    const caughtUp = mergeEvents(withLive, [event(3), event(4), event(5)]);
    expect(caughtUp.map((e) => e.seq)).toEqual([1, 2, 3, 4, 5, 6]);
    expect(hasGap(caughtUp)).toBe(false);
  });

  it("lastSeq is 0 for no events", () => {
    expect(lastSeq([])).toBe(0);
    expect(lastSeq([event(4), event(2)])).toBe(4);
  });
});

describe("applyServerMessage", () => {
  it("records running meetings from the snapshot", () => {
    const message: ServerMessage = {
      type: "snapshot",
      running: [{ meeting_id: "m-1", last_seq: 3 }],
    };
    expect(applyServerMessage(emptyRoom, message).running).toEqual(["m-1"]);
  });

  it("files live events under their meeting", () => {
    const state = applyServerMessage(emptyRoom, {
      type: "event",
      event: event(1, "m-2"),
    });
    expect(state.events["m-2"]?.map((e) => e.seq)).toEqual([1]);
  });

  it("merges catch-up replies", () => {
    const live = applyServerMessage(emptyRoom, {
      type: "event",
      event: event(3),
    });
    const caught = applyServerMessage(live, {
      type: "catch_up",
      meeting_id: "m-1",
      events: [event(1), event(2)],
    });
    expect(caught.events["m-1"]?.map((e) => e.seq)).toEqual([1, 2, 3]);
  });

  it("keeps manager answers and errors", () => {
    const answered = applyServerMessage(emptyRoom, {
      type: "manager_answer",
      answer: "All cash.",
    });
    const failed = applyServerMessage(answered, {
      type: "error",
      message: "no such meeting",
    });
    expect(failed.managerAnswers.map((n) => n.text)).toEqual(["All cash."]);
    expect(failed.errors.map((n) => n.text)).toEqual(["no such meeting"]);
  });
});
