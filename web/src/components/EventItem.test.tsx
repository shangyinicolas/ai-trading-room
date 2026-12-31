import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { EventItem } from "./EventItem";

afterEach(cleanup);

function dataStatus(content: Record<string, unknown>): Event {
  return {
    meeting_id: "m-1",
    seq: 1,
    at: "2026-11-18T20:00:00Z",
    sender: "system",
    type: "data_status",
    symbol: null,
    decision_id: null,
    parent_seq: null,
    content,
  };
}

const content = {
  scope: "symbol",
  symbol: "NVDA",
  items: [
    { source: "quote", state: "ok", detail: "fresh" },
    { source: "bars", state: "stale", detail: "last bar 3 days old" },
    { source: "news", state: "missing", detail: "no feed" },
    { source: "earnings", state: "note", detail: "report due Friday" },
  ],
};

function show(c: Record<string, unknown> = content) {
  render(<EventItem event={dataStatus(c)} name={(id) => id} isLive={false} />);
}

describe("data_status row", () => {
  it("renders one tag per item with the detail in the label", () => {
    show();
    expect(screen.getByText(/Data status/)).toBeTruthy();
    expect(screen.getByText(/NVDA/)).toBeTruthy();
    expect(screen.getAllByRole("img")).toHaveLength(4);
    const bars = screen.getByRole("img", {
      name: "Bars: stale, last bar 3 days old",
    });
    expect(bars.getAttribute("title")).toBe("Bars: stale, last bar 3 days old");
    expect(bars.textContent).toContain("!");
  });

  it("styles ok, stale and missing differently", () => {
    show();
    const cls = (name: RegExp) => screen.getByRole("img", { name }).className;
    const ok = cls(/^Quote/);
    const stale = cls(/^Bars/);
    const missing = cls(/^News/);
    expect(new Set([ok, stale, missing]).size).toBe(3);
    expect(stale).toContain("warn");
    expect(missing).toContain("down");
  });

  it("uses readable source names and a label", () => {
    show();
    expect(screen.getByText(/Data status/)).toBeTruthy();
    expect(screen.getByRole("img", { name: /^Bars: stale/ })).toBeTruthy();
    expect(screen.getByRole("img", { name: /^News: missing/ })).toBeTruthy();
  });

  it("omits the symbol for the meeting scope", () => {
    show({
      scope: "meeting",
      symbol: null,
      items: [{ source: "data servers", state: "ok", detail: "" }],
    });
    expect(screen.queryByText(/NVDA/)).toBeNull();
    expect(screen.getByRole("img", { name: "Data servers: ok" })).toBeTruthy();
  });
});

describe("status row", () => {
  it("draws nothing for a status without a stage, such as dropped claims", () => {
    const event = { ...dataStatus({}), type: "status" as const };
    event.content = { dropped_claims: [{ text: "x" }] };
    const { container } = render(
      <EventItem event={event} name={(id) => id} isLive={false} />,
    );
    expect(container.textContent).toBe("");
  });
});
