import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Event, EventType, MeetingOut, RolesOut } from "../api/types.gen";
import type { RoomState as SocketRoom } from "../state/events";
import { RiverPage } from "./RiverPage";

const mocks = vi.hoisted(() => ({
  meetings: vi.fn(),
  roles: vi.fn(),
  events: vi.fn(),
}));

const socket = vi.hoisted(() => ({ room: null as unknown }));

vi.mock("../api/client", () => ({ api: mocks, isLoggedOut: () => false }));
vi.mock("../state/useMeetingSocket", () => ({
  useMeetingSocket: () => ({
    room: socket.room,
    connected: true,
    send: () => true,
    ingest: () => {},
  }),
}));

let seq = 0;
function ev(
  type: EventType,
  sender: string,
  content: Record<string, unknown>,
  symbol: string,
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

function history(): Event[] {
  seq = 0;
  const one = (s: string) => [
    ev(
      "status",
      "system",
      { stage: "analysts", roles: ["technical_analyst"] },
      s,
    ),
    ev(
      "tool_call",
      "technical_analyst",
      { server: "market-data", call_id: `c${s}` },
      s,
    ),
    ev(
      "speech",
      "technical_analyst",
      {
        claims: [
          { text: `${s} broke out`, stance: "bullish", sources: [] },
          { text: `${s} is stretched`, stance: "bearish", sources: [] },
        ],
      },
      s,
    ),
    ev("status", "system", { stage: "trader", roles: ["trader"] }, s),
    ev(
      "decision",
      "trader",
      { symbol: s, rating: "buy", target_weight_pct: "0.05", rationale: "r" },
      s,
    ),
  ];
  return [...one("NVDA"), ...one("AAPL")];
}

const MEETING: MeetingOut = {
  meeting_id: "m1",
  kind: "premarket",
  status: "finished",
  symbols: ["NVDA", "AAPL"],
  started_at: new Date(Date.UTC(2026, 11, 18, 14)).toISOString(),
  ended_at: null,
  trigger: "schedule",
};

const ROLES: RolesOut = {
  roles: ["technical_analyst", "trader"].map((id) => ({
    id,
    display_name: id === "trader" ? "Trader" : "Technical Analyst",
    kind: "llm",
    model: "m",
    mcp_servers: [],
    skills: [],
  })),
  meetings: {},
};

const size = (prop: "clientWidth" | "clientHeight", value: number) =>
  Object.defineProperty(HTMLElement.prototype, prop, {
    configurable: true,
    get: () => value,
  });

beforeEach(() => {
  size("clientWidth", 390);
  size("clientHeight", 600);
  socket.room = {
    events: { m1: history() },
    running: [],
    managerAnswers: [],
    errors: [],
  } satisfies SocketRoom;
  mocks.meetings.mockResolvedValue([MEETING]);
  mocks.roles.mockResolvedValue(ROLES);
  mocks.events.mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  size("clientWidth", 0);
  size("clientHeight", 0);
});

describe("RiverPage", () => {
  it("draws the last decided symbol and switches with the chips", async () => {
    render(<RiverPage onLoggedOut={() => {}} />);
    const aapl = await screen.findByRole("button", { name: "AAPL" });
    expect(aapl.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("river-decision").textContent).toContain("AAPL");
    fireEvent.click(screen.getByRole("button", { name: "NVDA" }));
    await waitFor(() =>
      expect(screen.getByTestId("river-decision").textContent).toContain(
        "NVDA",
      ),
    );
  });

  it("opens a bar's card with its flows and claims, and closes it", async () => {
    render(<RiverPage onLoggedOut={() => {}} />);
    const bar = await screen.findByRole("button", { name: /^Technical 2$/ });
    fireEvent.click(bar);
    expect(bar.getAttribute("aria-pressed")).toBe("true");
    const card = screen.getByTestId("river-card");
    expect(within(card).getByText("AAPL broke out")).toBeTruthy();
    expect(within(card).getByText("market-data")).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("river-card")).toBeNull());
  });

  it("lists the symbol's speeches and filters them to a picked role", async () => {
    render(<RiverPage onLoggedOut={() => {}} />);
    const panel = await screen.findByTestId("transcript-panel");
    await waitFor(() =>
      expect(within(panel).getByText("AAPL broke out")).toBeTruthy(),
    );
    expect(within(panel).queryByText("NVDA broke out")).toBeNull();
    expect(within(panel).getByText("1 speeches")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^Trader/ }));
    expect(within(panel).getByText("Only Trader")).toBeTruthy();
    expect(within(panel).queryByText("AAPL broke out")).toBeNull();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Show everyone" }),
    );
    expect(within(panel).getByText("AAPL broke out")).toBeTruthy();
  });
});
