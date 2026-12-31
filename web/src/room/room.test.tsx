import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Agenda, AgendaStrip } from "./Agenda";
import { SYMBOLS_STEP } from "./agendaModel";
import type { RoomState } from "./roomState";
import { Stage, type StageProps } from "./Stage";
import { WaitingArea } from "./WaitingArea";

function mockMedia({ phone = false } = {}) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("max-width") && phone,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

beforeEach(() => mockMedia());

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(children: ReactNode) {
  return render(children);
}

const ROSTER = [
  "manager",
  "technical_analyst",
  "bull_researcher",
  "bear_researcher",
  "trader",
  "research_manager",
];

function room(over: Partial<RoomState> = {}): RoomState {
  return {
    seated: ROSTER.filter((id) => id !== "research_manager"),
    waiting: ["research_manager"],
    next: "research_manager",
    speaker: "bear_researcher",
    bubble: "Volatility grew before the breakout; it may be false.",
    stages: [],
    ...over,
  };
}

function stage(over: Partial<StageProps> = {}) {
  return show(
    <Stage
      title="XLC · premarket"
      roster={ROSTER}
      state={room()}
      counts={new Map([["technical_analyst", 3]])}
      ended={false}
      topic={{ symbol: "XLC", i: 3, n: 11, stage: "debate" }}
      fallbackTopic="premarket"
      cards={[
        { title: "XLC brief", sub: "Bull and bear debate", zone: "analysis" },
      ]}
      speakerFor="00:42"
      {...over}
    />,
  );
}

describe("Stage", () => {
  it("puts every role on the ring and marks only the speaker", () => {
    const { container } = stage();
    const seats = [...container.querySelectorAll("[data-seat]")].map((el) =>
      el.getAttribute("data-seat"),
    );
    expect(seats.sort()).toEqual(
      ROSTER.filter((id) => id !== "research_manager").sort(),
    );
    expect(
      container.querySelector('[data-waiting-seat="research_manager"]'),
    ).not.toBe(null);
    const speaking = container.querySelectorAll('[data-speaking="true"]');
    expect(speaking).toHaveLength(1);
    expect(speaking[0]?.getAttribute("data-seat")).toBe("bear_researcher");
    expect(container.querySelector('[data-part="beam"]')).not.toBe(null);
  });

  it("labels seat states in words, not ids", () => {
    stage();
    expect(
      screen.getByRole("button", { name: "technical analyst · Spoke 3" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "trader · Not yet" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "research manager · Waiting to sit" }),
    ).toBeTruthy();
    expect(screen.getByText("XLC")).toBeTruthy();
    expect(screen.getByText("Symbol 3 / 11")).toBeTruthy();
    expect(screen.queryByText(/_/)).toBe(null);
  });

  it("selects a seat with the keyboard", () => {
    stage();
    const seat = screen.getByRole("button", { name: "trader · Not yet" });
    fireEvent.keyDown(seat, { key: "Enter" });
    expect(seat.getAttribute("aria-pressed")).toBe("true");
  });

  it("draws no beam without a speaker and says who did not attend", () => {
    const { container } = stage({
      state: room({ speaker: null, bubble: null }),
      ended: true,
    });
    expect(container.querySelector('[data-part="beam"]')).toBe(null);
    expect(
      screen.getByRole("button", { name: "research manager · Did not attend" }),
    ).toBeTruthy();
  });

  it("shows an empty room with a message when nobody is seated", () => {
    stage({ roster: [], state: room({ seated: [], waiting: [] }) });
    expect(screen.getByRole("status").textContent).toContain(
      "Nobody is in the room yet",
    );
  });

  it("becomes the phone layout with short names", () => {
    mockMedia({ phone: true });
    const { container } = stage();
    expect(container.querySelector('section[data-compact="true"]')).not.toBe(
      null,
    );
    expect(screen.getByText("technical")).toBeTruthy();
  });
});

describe("WaitingArea", () => {
  it("marks the next role, queues the rest and shows when one was called", () => {
    const { container } = show(
      <WaitingArea
        waiting={["research_manager", "trader", "news_analyst"]}
        next="research_manager"
        calledAt={{ news_analyst: "08:42" }}
      />,
    );
    const next = container.querySelector('[data-role="research_manager"]');
    const other = container.querySelector('[data-role="trader"]');
    expect(next?.getAttribute("data-next")).toBe("true");
    expect(within(next as HTMLElement).getByText("Next")).toBeTruthy();
    expect(other?.hasAttribute("data-next")).toBe(false);
    expect(within(other as HTMLElement).getByText("Queued")).toBeTruthy();
    expect(screen.getByText("called 08:42")).toBeTruthy();
  });

  it("says when nobody is waiting", () => {
    show(<WaitingArea waiting={[]} next={null} />);
    expect(screen.getByText("Nobody is waiting.")).toBeTruthy();
  });
});

const STEPS = [
  { id: "manager_open", state: "done" as const, at: "2026-12-17T13:30:00Z" },
  { id: "list_review", state: "done" as const, at: "2026-12-17T13:31:00Z" },
  { id: SYMBOLS_STEP, state: "now" as const, at: "2026-12-17T13:33:00Z" },
  { id: "manager_close", state: "todo" as const, at: null },
];

describe("Agenda", () => {
  it("lists the steps by name with the current symbol", () => {
    const { container } = show(
      <Agenda
        steps={STEPS}
        topic={{ symbol: "XLC", i: 3, n: 11, stage: "debate" }}
        symbolCount={11}
      />,
    );
    const items = [...container.querySelectorAll("li")];
    expect(items.map((li) => li.getAttribute("data-state"))).toEqual([
      "done",
      "done",
      "now",
      "todo",
    ]);
    expect(items[2]?.getAttribute("aria-current")).toBe("step");
    expect(screen.getByText("List round")).toBeTruthy();
    expect(
      screen.getByText("XLC · 3 / 11 · Bull and bear debate"),
    ).toBeTruthy();
    expect(screen.getByText("11 symbols")).toBeTruthy();
    expect(container.textContent).not.toMatch(/list_round|manager_open/);
    expect(screen.getByRole("region", { name: "Agenda" })).toBeTruthy();
  });

  it("fits on one line on a phone", () => {
    show(
      <AgendaStrip
        steps={STEPS}
        topic={{ symbol: "XLC", i: 3, n: 11, stage: null }}
      />,
    );
    const strip = screen.getByRole("navigation", { name: "Agenda" });
    expect(strip.textContent).toBe(
      "Manager opensList reviewList round 3/11Manager closes",
    );
  });
});
