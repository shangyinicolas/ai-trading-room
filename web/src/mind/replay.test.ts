import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import {
  atEnd,
  closedReplay,
  type Replay,
  type ReplayAction,
  replayReducer,
  stepDelay,
} from "./replay";

const run = (state: Replay, ...actions: ReplayAction[]) =>
  actions.reduce(replayReducer, state);

describe("replayReducer", () => {
  const opened = run(closedReplay, { type: "open", total: 3 });

  it("opens a meeting complete and paused", () => {
    expect(opened).toEqual({ cursor: 3, total: 3, playing: false });
    expect(atEnd(opened)).toBe(true);
  });

  it("plays from the start when at the end", () => {
    expect(run(opened, { type: "play" })).toEqual({
      cursor: 0,
      total: 3,
      playing: true,
    });
  });

  it("steps one event per tick and stops at the end", () => {
    const s = run(opened, { type: "play" }, { type: "tick" });
    expect(s).toMatchObject({ cursor: 1, playing: true });
    const end = run(s, { type: "tick" }, { type: "tick" });
    expect(end).toEqual({ cursor: 3, total: 3, playing: false });
    expect(run(end, { type: "tick" })).toBe(end);
  });

  it("ignores ticks while paused and resumes where it was", () => {
    const paused = run(
      opened,
      { type: "play" },
      { type: "tick" },
      { type: "pause" },
      { type: "tick" },
    );
    expect(paused).toEqual({ cursor: 1, total: 3, playing: false });
    expect(run(paused, { type: "play" })).toMatchObject({
      cursor: 1,
      playing: true,
    });
  });

  it("restarts from zero and plays", () => {
    const s = run(opened, { type: "seek", cursor: 2 }, { type: "restart" });
    expect(s).toEqual({ cursor: 0, total: 3, playing: true });
    expect(run(closedReplay, { type: "restart" }).playing).toBe(false);
  });

  it("follows new events only when at the end", () => {
    expect(run(opened, { type: "grow", total: 5 })).toEqual({
      cursor: 5,
      total: 5,
      playing: false,
    });
    const mid = run(
      opened,
      { type: "seek", cursor: 1 },
      { type: "grow", total: 5 },
    );
    expect(mid).toEqual({ cursor: 1, total: 5, playing: false });
    const playing = run(
      opened,
      { type: "play" },
      { type: "tick" },
      { type: "grow", total: 9 },
    );
    expect(playing).toEqual({ cursor: 1, total: 9, playing: true });
  });

  it("clamps a seek and pauses", () => {
    const s = run(opened, { type: "play" }, { type: "seek", cursor: 99 });
    expect(s).toEqual({ cursor: 3, total: 3, playing: false });
    expect(run(opened, { type: "seek", cursor: -4 }).cursor).toBe(0);
  });

  it("does not play an empty meeting", () => {
    expect(run(closedReplay, { type: "play" }).playing).toBe(false);
  });
});

describe("stepDelay", () => {
  const of = (type: Event["type"]) => ({ type }) as Event;

  it("lingers on speech and hurries through tool traffic", () => {
    expect(stepDelay(of("speech"))).toBeGreaterThan(stepDelay(of("status")));
    expect(stepDelay(of("status"))).toBeGreaterThan(
      stepDelay(of("tool_result")),
    );
    expect(stepDelay(undefined)).toBeGreaterThan(0);
  });
});
