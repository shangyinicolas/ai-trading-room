import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AttendanceOut,
  Event,
  EventType,
  MeetingOut,
  RolesOut,
} from "../api/types.gen";
import type { RoomState as SocketRoom } from "../state/events";
import {
  defaultMeeting,
  SpherePage,
  shortName,
  shortSource,
} from "./SpherePage";

const mocks = vi.hoisted(() => ({
  meetings: vi.fn(),
  roles: vi.fn(),
  attendance: vi.fn(),
  events: vi.fn(),
}));

const socket = vi.hoisted(() => ({
  room: null as unknown,
  send: () => true,
  ingest: () => {},
}));

vi.mock("../api/client", () => ({
  api: mocks,
  isLoggedOut: () => false,
}));

vi.mock("../state/useMeetingSocket", () => ({
  useMeetingSocket: () => ({
    room: socket.room,
    connected: true,
    send: socket.send,
    ingest: socket.ingest,
  }),
}));

const SLOW = { timeout: 5000 };
const at = (minutes: number) =>
  new Date(Date.UTC(2026, 11, 18, 14, minutes)).toISOString();

function meeting(
  id: string,
  status: string,
  minutes: number,
  symbol: string,
): MeetingOut {
  return {
    meeting_id: id,
    kind: "premarket",
    status,
    symbols: [symbol],
    started_at: at(minutes),
    ended_at: null,
    trigger: "schedule",
  };
}

const ROLE_IDS = ["manager", "technical_analyst", "trader"];
const ROLES: RolesOut = {
  roles: ROLE_IDS.map((id) => ({
    id,
    display_name: id,
    kind: "llm",
    model: "m",
    mcp_servers: [],
    skills: [],
  })),
  meetings: { premarket: ROLE_IDS },
};
const ATTENDANCE = {
  core: [],
  deletable: [],
  max_analyst_invites: 2,
  kinds: [],
} as unknown as AttendanceOut;

let seq = 0;
function ev(
  meetingId: string,
  type: EventType,
  sender: string,
  content: Record<string, unknown>,
): Event {
  seq += 1;
  return {
    meeting_id: meetingId,
    seq,
    at: at(0),
    sender,
    type,
    symbol: "NVDA",
    decision_id: null,
    parent_seq: null,
    content,
  };
}

function history(meetingId: string): Event[] {
  seq = 0;
  return [
    ev(meetingId, "status", "system", {
      stage: "analysts",
      roles: ["technical_analyst"],
    }),
    ev(meetingId, "tool_call", "technical_analyst", {
      call_id: "ta#1",
      server: "moomoo",
      tool: "quote",
      arguments: {},
    }),
    ev(meetingId, "speech", "technical_analyst", {
      claims: [
        {
          text: "Price broke the 50-day line.",
          sources: ["ta#1"],
          stance: "bullish",
        },
      ],
    }),
  ];
}

function setup(meetings: MeetingOut[], running: string[] = []) {
  const events: Record<string, Event[]> = {};
  for (const m of meetings) events[m.meeting_id] = history(m.meeting_id);
  socket.room = {
    events,
    running,
    managerAnswers: [],
    errors: [],
  } satisfies SocketRoom;
  mocks.meetings.mockResolvedValue(meetings);
  mocks.roles.mockResolvedValue(ROLES);
  mocks.attendance.mockResolvedValue(ATTENDANCE);
  mocks.events.mockImplementation(async (id: string) => events[id] ?? []);
}

function renderPage(initialMeeting: string | null = null) {
  return render(
    <SpherePage initialMeeting={initialMeeting} onLoggedOut={() => {}} />,
  );
}

const size = (prop: "clientWidth" | "clientHeight", value: number) =>
  Object.defineProperty(HTMLElement.prototype, prop, {
    configurable: true,
    get: () => value,
  });

beforeEach(() => {
  size("clientWidth", 900);
  size("clientHeight", 600);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.restoreAllMocks();
  // jsdom's own: 0 for both.
  size("clientWidth", 0);
  size("clientHeight", 0);
});

describe("defaultMeeting", () => {
  it("prefers the live meeting, else the latest", () => {
    const old = meeting("old", "finished", 1, "AAPL");
    const late = meeting("late", "finished", 30, "MSFT");
    const live = meeting("live", "running", 10, "NVDA");
    expect(defaultMeeting([old, live, late], [])).toBe("live");
    expect(defaultMeeting([old, late], [])).toBe("late");
    expect(defaultMeeting([old, late], ["old"])).toBe("old");
    expect(defaultMeeting([], [])).toBeNull();
  });
});

describe("short names", () => {
  it("cuts role and source names for a small radar", () => {
    expect(shortName("Technical Analyst")).toBe("Technical");
    expect(shortName("Fundamentals Analyst")).toBe("Fundam.");
    expect(shortSource("market-data")).toBe("market");
    expect(shortSource("fundamentals")).toBe("fundam.");
  });
});

describe("SpherePage", () => {
  // The stage is there at once; the radar draws once a meeting is open.
  const radar = async () => {
    await screen.findByRole("img", { name: /Meeting radar/ }, SLOW);
    return screen.getByTestId("sphere-radar");
  };
  const slider = () =>
    screen.getByRole("slider", { name: "Replay position" }) as HTMLInputElement;

  it("opens the live meeting and draws its radar", async () => {
    setup([
      meeting("m-past", "finished", 40, "AAPL"),
      meeting("m-live", "running", 10, "NVDA"),
    ]);
    renderPage();
    const stage = await radar();
    expect(mocks.events).toHaveBeenCalledWith("m-live");
    expect(screen.getByTestId("sphere-mode").textContent).toBe("Live");
    await waitFor(() =>
      expect(stage.getAttribute("data-speaker")).toBe("technical_analyst"),
    );
    expect(
      screen.getByRole("button", { name: /technical_analyst/ }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: /moomoo/ })).toBeTruthy();
  });

  it("opens the latest meeting when none is live, still", async () => {
    setup([
      meeting("m-old", "finished", 5, "AAPL"),
      meeting("m-new", "finished", 50, "MSFT"),
    ]);
    renderPage();
    const stage = await radar();
    expect(mocks.events).toHaveBeenCalledWith("m-new");
    expect(screen.getByTestId("sphere-mode").textContent).toBe("Replay");
    await waitFor(() => expect(slider().value).toBe("3"));
    // A finished meeting at rest has nobody speaking.
    expect(stage.getAttribute("data-speaker")).toBe("");
  });

  it("switches meeting from the picker", async () => {
    setup([
      meeting("m-old", "finished", 5, "AAPL"),
      meeting("m-new", "finished", 50, "MSFT"),
    ]);
    renderPage();
    await radar();
    fireEvent.change(screen.getByRole("combobox"), {
      target: { value: "m-old" },
    });
    await waitFor(() => expect(mocks.events).toHaveBeenCalledWith("m-old"));
  });

  it("starts on the meeting the room asked for", async () => {
    setup([
      meeting("m-old", "finished", 5, "AAPL"),
      meeting("m-new", "finished", 50, "MSFT"),
    ]);
    renderPage("m-old");
    await radar();
    expect(mocks.events).toHaveBeenCalledWith("m-old");
    expect(mocks.events).not.toHaveBeenCalledWith("m-new");
  });

  it("replays with play, pause, restart and the timeline", async () => {
    setup([meeting("m-new", "finished", 50, "MSFT")]);
    renderPage();
    await radar();
    await waitFor(() => expect(slider().value).toBe("3"));
    const source = () => screen.queryByRole("button", { name: /moomoo/ });

    fireEvent.change(slider(), { target: { value: "1" } });
    expect(slider().value).toBe("1");
    expect(source()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    await waitFor(() => expect(Number(slider().value)).toBeGreaterThan(1), {
      timeout: 4000,
    });
    expect(source()).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    expect(slider().value).toBe("0");
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
    expect(source()).toBeNull();
  });

  it("locks on a role and lists its claims, then their citations", async () => {
    setup([meeting("m-new", "finished", 50, "MSFT")]);
    renderPage();
    await radar();
    fireEvent.click(
      await screen.findByRole("button", { name: /technical_analyst/ }),
    );
    const roleCard = screen.getByRole("region", { name: /Role/ });
    expect(within(roleCard).getByText(/Locked on/)).toBeTruthy();
    fireEvent.click(
      within(roleCard).getByRole("button", {
        name: /Price broke the 50-day line/,
      }),
    );
    const card = screen.getByRole("region", { name: /Claim/ });
    expect(within(card).getByText("Price broke the 50-day line.")).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: /moomoo/ }));
    const result = screen.getByRole("region", { name: /Tool result/ });
    expect(within(result).getByText(/Claims citing it: 1/)).toBeTruthy();
    fireEvent.click(within(result).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region", { name: /Tool result/ })).toBeNull();
  });

  it("shows a source's tool calls when it is picked", async () => {
    setup([meeting("m-new", "finished", 50, "MSFT")]);
    renderPage();
    await radar();
    fireEvent.click(await screen.findByRole("button", { name: /moomoo/ }));
    const sourceCard = screen.getByRole("region", { name: /moomoo/ });
    expect(within(sourceCard).getByText(/Tool calls: 1/)).toBeTruthy();
    expect(within(sourceCard).getByText(/Claims citing it: 1/)).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("region", { name: /moomoo/ })).toBeNull();
  });

  it("lists the speeches on a phone, filtered to a picked role", async () => {
    setup([meeting("m-new", "finished", 50, "MSFT")]);
    renderPage();
    await radar();
    const panel = screen.getByTestId("transcript-panel");
    await waitFor(() =>
      expect(
        within(panel).getByText("Price broke the 50-day line."),
      ).toBeTruthy(),
    );
    expect(within(panel).getByText("1 speeches")).toBeTruthy();
    fireEvent.click(
      await screen.findByRole("button", { name: /technical_analyst/ }),
    );
    expect(within(panel).getByText("Only technical_analyst")).toBeTruthy();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Show everyone" }),
    );
    expect(within(panel).queryByText(/^Only/)).toBeNull();
  });

  describe("on a wide screen", () => {
    beforeEach(() => {
      localStorage.clear();
      vi.stubGlobal("matchMedia", (query: string) => ({
        matches: query.includes("min-width"),
        addEventListener: () => {},
        removeEventListener: () => {},
      }));
    });
    afterEach(() => vi.unstubAllGlobals());

    const tab = (name: string) => screen.getByRole("tab", { name });

    it("switches the right column between the board and the speeches", async () => {
      setup([meeting("m-new", "finished", 50, "MSFT")]);
      renderPage();
      await radar();
      expect(tab("Board").getAttribute("aria-selected")).toBe("true");
      expect(screen.queryByTestId("transcript-panel")).toBeNull();
      fireEvent.click(tab("Speeches"));
      const panel = screen.getByTestId("transcript-panel");
      expect(
        within(panel).getByText("Price broke the 50-day line."),
      ).toBeTruthy();
      expect(localStorage.getItem("ai-trader.sphere.tab")).toBe("transcript");
    });

    it("opens a role's speeches from its card, and a source on the board", async () => {
      setup([meeting("m-new", "finished", 50, "MSFT")]);
      renderPage();
      await radar();
      const [roleButton] = await screen.findAllByRole("button", {
        name: /technical_analyst/,
      });
      fireEvent.click(roleButton as HTMLElement);
      fireEvent.click(
        screen.getByRole("button", { name: "Read their speeches" }),
      );
      expect(tab("Speeches").getAttribute("aria-selected")).toBe("true");
      const panel = screen.getByTestId("transcript-panel");
      expect(within(panel).getByText("Only technical_analyst")).toBeTruthy();

      // A source picked on the dial is read on the board.
      const dial = within(screen.getByTestId("sphere-radar"))
        .getAllByText(/moomoo/)[0]
        ?.closest("g");
      fireEvent.click(dial as Element);
      expect(tab("Board").getAttribute("aria-selected")).toBe("true");
      expect(screen.getByRole("region", { name: /moomoo/ })).toBeTruthy();
    });
  });

  it("says so when there are no meetings", async () => {
    setup([]);
    renderPage();
    expect(await screen.findByText(/No meetings yet/, {}, SLOW)).toBeTruthy();
    expect(screen.queryByRole("slider")).toBeNull();
  });
});
