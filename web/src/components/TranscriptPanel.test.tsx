import { describe, expect, it } from "vitest";
import type { Event, EventType } from "../api/types.gen";
import { currentSpeech, transcriptEvents } from "./TranscriptPanel";

let seq = 0;
function ev(
  type: EventType,
  sender: string,
  content: Record<string, unknown> = {},
  symbol: string | null = "NVDA",
): Event {
  seq += 1;
  return {
    meeting_id: "m1",
    seq,
    at: new Date(Date.UTC(2026, 11, 18, 14, 0, seq)).toISOString(),
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: null,
    content,
  };
}

const stage = (name: string, symbol: string | null = "NVDA") =>
  ev("status", "system", { stage: name }, symbol);

describe("transcriptEvents", () => {
  it("keeps only what people say, dropping tool calls and empty dividers", () => {
    seq = 0;
    const events = [
      stage("analysts"),
      ev("tool_call", "technical_analyst", { tool: "get_bars" }),
      ev("tool_result", "technical_analyst", {}),
      ev("speech", "technical_analyst", { text: "a" }),
      stage("orders"),
      ev("order_status", "execution", { status: "submitted" }),
      stage("close"),
      ev("decision", "portfolio_manager", { rating: "Hold" }),
    ];
    const kept = transcriptEvents(events, { speechOnly: true });
    expect(kept.map((e) => e.type)).toEqual([
      "status",
      "speech",
      "status",
      "decision",
    ]);
    expect(kept.map((e) => e.content.stage ?? null)).toEqual([
      "analysts",
      null,
      "close",
      null,
    ]);
    expect(transcriptEvents(events, {})).toHaveLength(events.length);
  });

  it("keeps one role's events with the dividers that lead to them", () => {
    seq = 0;
    const events = [
      stage("analysts"),
      ev("speech", "technical_analyst", { text: "a" }),
      ev("speech", "news_analyst", { text: "b" }),
      stage("debate"),
      ev("speech", "bull_researcher", { text: "c" }),
      stage("trader"),
      ev("speech", "technical_analyst", { text: "d" }),
      stage("risk"),
    ];
    const out = transcriptEvents(events, { role: "technical_analyst" });
    expect(out.map((e) => e.seq)).toEqual([1, 2, 6, 7]);
  });

  it("keeps the symbol's events and those on no symbol", () => {
    seq = 0;
    const events = [
      ev("speech", "manager", { text: "open" }, null),
      ev("speech", "technical_analyst", { text: "n" }, "NVDA"),
      ev("speech", "technical_analyst", { text: "a" }, "AAPL"),
    ];
    expect(
      transcriptEvents(events, { symbol: "AAPL" }).map((e) => e.seq),
    ).toEqual([1, 3]);
    expect(transcriptEvents(events, {})).toHaveLength(3);
  });
});

describe("currentSpeech", () => {
  it("finds the speaker's latest speech, or anyone's", () => {
    seq = 0;
    const events = [
      ev("speech", "trader", { text: "x" }),
      ev("speech", "manager", { text: "y" }),
      ev("tool_call", "trader"),
    ];
    expect(currentSpeech(events, "trader")).toBe(1);
    expect(currentSpeech(events)).toBe(2);
    expect(currentSpeech(events, null)).toBeNull();
    expect(currentSpeech(events, "risk")).toBeNull();
  });
});
