import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Event, WatchlistOut } from "../api/types.gen";
import { EventItem } from "./EventItem";
import { WatchlistPanel } from "./WatchlistPanel";

afterEach(cleanup);

const LIST: WatchlistOut = {
  breadth: 55.4,
  seeded_at: "2026-11-19T12:00:00Z",
  scheduler_on: true,
  entries: [
    { symbol: "SPY", kind: "etf", sector: null, reason: "index", held: false },
    {
      symbol: "XLE",
      kind: "etf",
      sector: null,
      reason: "energy strong",
      held: false,
    },
    {
      symbol: "XOM",
      kind: "stock",
      sector: "XLE",
      reason: "leader",
      held: true,
    },
  ],
  changes: [
    {
      change_id: 7,
      symbol: "XOM",
      action: "add",
      reason: "energy leader",
      source: "meeting:m-1",
      created_at: "2026-11-19T13:00:00Z",
      undoable: true,
    },
    {
      change_id: 1,
      symbol: "SPY",
      action: "add",
      reason: "index",
      source: "seed",
      created_at: "2026-11-19T12:00:00Z",
      undoable: false,
    },
  ],
};

function panel(overrides: Partial<Parameters<typeof WatchlistPanel>[0]> = {}) {
  const props = {
    list: LIST,
    onStart: vi.fn(async () => null),
    onSeed: vi.fn(async () => null),
    onUndo: vi.fn(async () => null),
    ...overrides,
  };
  render(<WatchlistPanel {...props} />);
  return props;
}

describe("WatchlistPanel", () => {
  it("shows breadth, grouped entries and holdings", () => {
    panel();
    expect(screen.getByText(/Breadth 55/)).toBeTruthy();
    expect(screen.getByText("ETFs")).toBeTruthy();
    expect(screen.getByText("Stocks")).toBeTruthy();
    expect(screen.getByText("energy strong")).toBeTruthy();
    expect(screen.getByText("held")).toBeTruthy();
  });

  it("starts a pre-market meeting with one click", () => {
    const props = panel();
    fireEvent.click(
      screen.getByRole("button", { name: "Start pre-market meeting" }),
    );
    expect(props.onStart).toHaveBeenCalledOnce();
  });

  it("asks before regenerating", () => {
    const props = panel();
    fireEvent.click(screen.getByRole("button", { name: "Regenerate list" }));
    expect(props.onSeed).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole("button", { name: "Yes, replace the list" }),
    );
    expect(props.onSeed).toHaveBeenCalledOnce();
  });

  it("undoes only undoable changes and shows refusals", async () => {
    const props = panel({ onUndo: vi.fn(async () => "XOM was changed again") });
    fireEvent.click(screen.getByText(/Changes \(2\)/));
    const undo = screen.getAllByRole("button", { name: "Undo" });
    expect(undo).toHaveLength(1);
    fireEvent.click(undo[0] as HTMLElement);
    expect(props.onUndo).toHaveBeenCalledWith(7);
    expect(await screen.findByText("XOM was changed again")).toBeTruthy();
  });

  it("warns when the scheduler is off", () => {
    panel({ list: { ...LIST, scheduler_on: false } });
    expect(
      screen.getByText("Scheduler is off: queued orders will not be sent"),
    ).toBeTruthy();
  });

  it("says when no list exists yet", () => {
    panel({ list: { ...LIST, entries: [], changes: [], seeded_at: null } });
    expect(screen.getByText(/No list yet/)).toBeTruthy();
  });
});

describe("list_review event", () => {
  it("shows adds, removes, picks and refused entries", () => {
    const event: Event = {
      meeting_id: "m-1",
      seq: 3,
      at: "2026-11-19T13:00:00Z",
      sender: "research_manager",
      type: "list_review",
      symbol: null,
      decision_id: null,
      parent_seq: null,
      content: {
        adds: [{ symbol: "XOM", reason: "energy" }],
        removes: [{ symbol: "XLK", reason: "weak" }],
        picks: [{ symbol: "XOM", reason: "best" }],
        dropped: [{ symbol: "TINY", reason: "hot", why: "not in pool" }],
        symbols: ["XOM"],
      },
    };
    render(
      <EventItem
        event={event}
        name={() => "Research Manager"}
        isLive={false}
      />,
    );
    expect(screen.getByText(/Added XOM/)).toBeTruthy();
    expect(screen.getByText(/Removed XLK/)).toBeTruthy();
    expect(screen.getByText(/Picked XOM/)).toBeTruthy();
    expect(screen.getByText(/TINY: not in pool/)).toBeTruthy();
  });
});
