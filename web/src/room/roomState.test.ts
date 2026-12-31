import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { roomState } from "./roomState";

let seq = 0;
const ev = (
  type: Event["type"],
  sender: string,
  content: object,
  symbol: string | null = null,
): Event =>
  ({
    meeting_id: "m1",
    seq: ++seq,
    at: `2026-12-17T00:00:${String(seq).padStart(2, "0")}Z`,
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: null,
    content,
  }) as Event;

const pres = {
  inRoom: ["manager", "analyst"],
  waiting: ["risk", "trader"],
  benchStage: { risk: "risk", trader: "trade" },
};

describe("roomState", () => {
  const events = [
    ev("status", "manager", { stage: "scan", roles: ["manager", "analyst"] }),
    ev("speech", "analyst", { text: "old" }),
    ev("status", "manager", { stage: "debate", roles: ["analyst"] }),
    ev("speech", "analyst", {
      claims: [
        { text: "Up", sources: [] },
        { text: "more", sources: [] },
      ],
    }),
    ev("status", "manager", { stage: "risk", roles: [], skipped: true }),
  ];
  it("lists stages with states", () => {
    const s = roomState(events.slice(0, 4), pres);
    expect(s.stages.map((x) => [x.stage, x.state])).toEqual([
      ["scan", "done"],
      ["debate", "now"],
    ]);
    expect(s.stages[0]?.at).toBe(events[0]?.at);
    expect(s.seated).toEqual(["manager", "analyst"]);
  });
  it("marks skipped stages", () => {
    const s = roomState(events, pres);
    expect(s.stages[2]?.state).toBe("skipped");
  });
  it("finds the speaker and joins claims into the bubble", () => {
    const s = roomState(events.slice(0, 4), pres);
    expect(s.speaker).toBe("analyst");
    expect(s.bubble).toBe("Up more");
  });
  it("truncates the bubble at 60 characters", () => {
    const long = "x".repeat(100);
    const s = roomState(
      [
        ev("status", "m", { stage: "a", roles: ["analyst"] }),
        ev("speech", "analyst", { text: long }),
      ],
      pres,
    );
    expect(s.bubble).toHaveLength(60);
    expect(s.bubble?.endsWith("…")).toBe(true);
  });
  it("has no speaker when the meeting is not live", () => {
    const s = roomState(events.slice(0, 4), pres, { live: false });
    expect(s.speaker).toBeNull();
    expect(s.stages.every((x) => x.state === "done")).toBe(true);
  });
  it("picks next from the next not-started stage, else the first waiting", () => {
    expect(roomState(events.slice(0, 4), pres).next).toBe("risk");
    expect(roomState(events, pres).next).toBe("trader");
    expect(roomState([], { inRoom: [], waiting: ["a", "b"] }).next).toBe("a");
    expect(roomState([], { inRoom: [], waiting: [] }).next).toBeNull();
  });

  it("shows the current symbol's stages, with todo from stageOrder", () => {
    const two = [
      ev("status", "manager", { stage: "scan", roles: ["analyst"] }, "AAA"),
      ev(
        "status",
        "manager",
        { stage: "risk", roles: [], skipped: true },
        "AAA",
      ),
      ev("status", "manager", { stage: "scan", roles: ["analyst"] }, "BBB"),
    ];
    const s = roomState(two, pres, { stageOrder: ["scan", "risk", "trade"] });
    expect(s.stages.map((x) => [x.stage, x.state])).toEqual([
      ["scan", "now"],
      ["risk", "todo"],
      ["trade", "todo"],
    ]);
    const none = roomState(two, pres);
    expect(none.stages.map((x) => x.stage)).toEqual(["scan"]);
    const called = [
      ...two,
      ev("status", "manager", { stage: "risk", roles: ["risk"] }, "BBB"),
    ];
    expect(
      roomState(called, pres).stages.map((x) => [x.stage, x.state]),
    ).toEqual([
      ["scan", "done"],
      ["risk", "now"],
    ]);
  });
  it("has no speaker until someone speaks in the current stage", () => {
    const ev1 = [
      ev("status", "manager", { stage: "a", roles: ["analyst"] }),
      ev("speech", "analyst", { text: "earlier" }),
      ev("status", "manager", { stage: "b", roles: ["analyst"] }),
    ];
    const s = roomState(ev1, pres);
    expect(s.speaker).toBeNull();
    expect(s.bubble).toBeNull();
  });
  it("lets the manager speak but never user or system", () => {
    const base = ev("status", "manager", { stage: "a", roles: ["analyst"] });
    const mgr = roomState(
      [base, ev("speech", "manager", { text: "Answer" })],
      pres,
    );
    expect(mgr.speaker).toBe("manager");
    const usr = roomState(
      [
        base,
        ev("speech", "analyst", { text: "hi" }),
        ev("speech", "user", { text: "q" }),
      ],
      pres,
    );
    expect(usr.speaker).toBe("analyst");
  });
  it("truncates by code points", () => {
    const s = roomState(
      [
        ev("status", "m", { stage: "a", roles: ["analyst"] }),
        ev("speech", "analyst", { text: "😀".repeat(80) }),
      ],
      pres,
    );
    expect(Array.from(s.bubble ?? "")).toHaveLength(60);
  });
});
