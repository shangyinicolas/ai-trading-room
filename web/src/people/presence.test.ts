import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { presence } from "./presence";

let seq = 0;
const ev = (type: Event["type"], sender: string, content: object): Event =>
  ({
    meeting_id: "m1",
    seq: ++seq,
    at: "2026-12-17T00:00:00Z",
    sender,
    type,
    symbol: null,
    decision_id: null,
    parent_seq: null,
    content,
  }) as Event;

describe("presence", () => {
  const base = {
    kindRoles: ["manager", "analyst", "bench_a", "bench_b"],
    bench: ["bench_a", "bench_b"],
    pins: [] as string[],
    events: [] as Event[],
  };
  it("keeps the bench waiting when nothing calls them", () => {
    expect(presence(base)).toEqual({
      inRoom: ["manager", "analyst"],
      waiting: ["bench_a", "bench_b"],
    });
  });
  it("seats pinned bench roles", () => {
    const p = presence({ ...base, pins: ["bench_a"] });
    expect(p.inRoom).toContain("bench_a");
    expect(p.waiting).toEqual(["bench_b"]);
  });
  it("seats bench roles named in a status or speaking", () => {
    const p = presence({
      ...base,
      events: [
        ev("status", "manager", { stage: "x", roles: ["bench_a"] }),
        ev("speech", "bench_b", { text: "hi" }),
      ],
    });
    expect(p.waiting).toEqual([]);
    expect(p.inRoom).toEqual(["manager", "analyst", "bench_a", "bench_b"]);
  });
});
