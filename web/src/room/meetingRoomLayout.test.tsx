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
import { MeetingRoom } from "../components/MeetingRoom";
import { i18n } from "../i18n";
import type { RoomState as SocketRoom } from "../state/events";

const mocks = vi.hoisted(() => ({
  meetings: vi.fn(),
  summary: vi.fn(),
  watchlist: vi.fn(),
  reflections: vi.fn(),
  scheduleToday: vi.fn(),
  roles: vi.fn(),
  attendance: vi.fn(),
  events: vi.fn(),
  startMeeting: vi.fn(),
  seedWatchlist: vi.fn(),
  undoChange: vi.fn(),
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

const en = i18n;
const SLOW = { timeout: 10000 };

function fakeContext() {
  const store: Record<string, unknown> = {};
  return new Proxy(store, {
    get(target, prop) {
      if (typeof prop !== "string") return undefined;
      if (prop in target) return target[prop];
      if (prop === "createRadialGradient")
        return () => ({ addColorStop: () => {} });
      return () => {};
    },
    set(target, prop, value) {
      if (typeof prop === "string") target[prop] = value;
      return true;
    },
  });
}

/** A window `width` px wide: min-/max-width queries answer for it. */
function mockWidth(width: number) {
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = /min-width:\s*(\d+)px/.exec(query);
    const max = /max-width:\s*(\d+)px/.exec(query);
    const matches =
      (min ? width >= Number(min[1]) : true) &&
      (max ? width <= Number(max[1]) : true) &&
      (min !== null || max !== null);
    return {
      matches,
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    };
  });
}

const today = new Date().toISOString();

const MEETINGS: MeetingOut[] = [
  {
    meeting_id: "m-live",
    kind: "premarket",
    status: "running",
    symbols: ["NVDA"],
    started_at: today,
    ended_at: null,
    trigger: "schedule",
  },
  {
    meeting_id: "m-past",
    kind: "premarket",
    status: "finished",
    symbols: ["AAPL"],
    started_at: today,
    ended_at: today,
    trigger: "schedule",
  },
];

const ROLE_IDS = [
  "manager",
  "technical_analyst",
  "news_analyst",
  "sentiment_analyst",
  "trader",
];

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
  kinds: [
    {
      kind: "premarket",
      bench: [
        {
          id: "sentiment_analyst",
          display_name: "Sentiment Analyst",
          description: "Reads the crowd.",
          group: false,
          stage: "analysts",
        },
      ],
      pins: [],
      history: [],
      review: null,
    },
  ],
} as unknown as AttendanceOut;

let seq = 0;
function event(
  meetingId: string,
  symbol: string,
  type: EventType,
  sender: string,
  content: Record<string, unknown>,
): Event {
  seq += 1;
  return {
    meeting_id: meetingId,
    seq,
    at: today,
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: null,
    content,
  };
}

function room(): SocketRoom {
  seq = 0;
  const live = [
    event("m-live", "NVDA", "status", "system", {
      stage: "manager_open",
      roles: ["manager"],
    }),
    event("m-live", "NVDA", "speech", "manager", { text: "Welcome." }),
    event("m-live", "NVDA", "status", "system", {
      stage: "analysts",
      roles: ["technical_analyst", "news_analyst"],
    }),
    event("m-live", "NVDA", "speech", "technical_analyst", {
      text: "The trend is up.",
    }),
  ];
  const past = [
    event("m-past", "AAPL", "status", "system", {
      stage: "analysts",
      roles: ["technical_analyst", "sentiment_analyst"],
    }),
    event("m-past", "AAPL", "speech", "sentiment_analyst", {
      text: "The crowd is calm.",
    }),
  ];
  return {
    events: { "m-live": live, "m-past": past },
    running: ["m-live"],
    managerAnswers: [],
    errors: [],
  } as SocketRoom;
}

beforeEach(() => {
  socket.room = room();
  vi.stubGlobal("requestAnimationFrame", () => 1);
  vi.stubGlobal("cancelAnimationFrame", () => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() =>
    fakeContext()) as never);
  mocks.meetings.mockResolvedValue(MEETINGS);
  mocks.summary.mockResolvedValue({
    cash_usd: "1000",
    equity_usd: "1000",
    effective_equity_usd: "1000",
    broker: "fake",
    llm_cost_usd: "0",
    llm_cost_aud: "0",
  });
  mocks.watchlist.mockResolvedValue({
    entries: [],
    changes: [],
    breadth: 55,
    scheduler_on: true,
    seeded_at: null,
  });
  mocks.reflections.mockResolvedValue({ pending: 0 });
  mocks.scheduleToday.mockResolvedValue({ premarket: null });
  mocks.roles.mockResolvedValue(ROLES);
  mocks.attendance.mockResolvedValue(ATTENDANCE);
  mocks.events.mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function show() {
  return render(<MeetingRoom onLoggedOut={() => {}} />);
}

/** Opens the meetings drawer and picks the meeting for `symbol`. */
async function pick(symbol: string) {
  fireEvent.click(screen.getByRole("button", { name: en.t("meetings") }));
  const item = await screen.findByRole(
    "button",
    { name: new RegExp(symbol) },
    SLOW,
  );
  fireEvent.click(item);
}

function seatIds(container: HTMLElement): string[] {
  return [...container.querySelectorAll("[data-seat]")].map(
    (el) => el.getAttribute("data-seat") ?? "",
  );
}

describe("meeting room layout", () => {
  it("shows waiting area, stage, agenda and transcript for a running meeting", async () => {
    mockWidth(1440);
    const { container } = show();
    await pick("NVDA");

    await waitFor(
      () =>
        expect(seatIds(container).sort()).toEqual(
          ["manager", "news_analyst", "technical_analyst", "trader"].sort(),
        ),
      SLOW,
    );
    expect(container.querySelector("main")?.getAttribute("data-layout")).toBe(
      "wide",
    );

    const waiting = screen.getByRole("complementary", {
      name: en.t("waitingArea"),
    });
    expect(waiting.querySelector('[data-role="sentiment_analyst"]')).not.toBe(
      null,
    );
    expect(waiting.getAttribute("data-compact")).toBe("false");

    const stage = container.querySelector('section[data-compact="false"]');
    expect(stage?.getAttribute("aria-label")).toBe("NVDA · premarket");
    expect(
      container.querySelector(
        '[data-seat="technical_analyst"][data-speaking="true"]',
      ),
    ).not.toBe(null);

    const agenda = screen.getByRole("region", { name: en.t("agenda") });
    const states = [...agenda.querySelectorAll("li")].map((li) =>
      li.getAttribute("data-state"),
    );
    expect(states).toEqual(["done", "done", "now", "todo"]);
    expect(agenda.textContent).toContain("NVDA · 1 / 1 · Analyst reports");

    const transcript = screen.getByRole("region", { name: en.t("transcript") });
    expect(within(transcript).getByText("The trend is up.")).toBeTruthy();
    expect(
      within(transcript).getByRole("button", { name: en.t("send") }),
    ).toBeTruthy();
  });

  it("keeps meeting list, history, roles and watchlist reachable", async () => {
    mockWidth(1440);
    show();
    expect(screen.getByRole("button", { name: en.t("history") })).toBeTruthy();
    expect(screen.getByRole("button", { name: en.t("roles") })).toBeTruthy();
    expect(screen.getByRole("button", { name: en.t("send") })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: en.t("meetings") }));
    expect(
      await screen.findByRole(
        "region",
        { name: en.t("considerationList") },
        SLOW,
      ),
    ).toBeTruthy();
    expect(
      await screen.findByRole("button", { name: /NVDA/ }, SLOW),
    ).toBeTruthy();
  });

  it("shows an empty room before a meeting is picked", async () => {
    mockWidth(1440);
    mocks.meetings.mockResolvedValue(MEETINGS.slice(1));
    const { container } = show();
    await waitFor(() => expect(mocks.attendance).toHaveBeenCalled(), SLOW);
    expect(seatIds(container)).toEqual([]);
    expect(screen.getByText(en.t("roomEmpty"))).toBeTruthy();
    expect(screen.queryByRole("region", { name: en.t("agenda") })).toBe(null);
  });

  it("seats a past meeting's attendees with no halo and nothing current", async () => {
    mockWidth(1440);
    const { container } = show();
    await pick("AAPL");

    await waitFor(
      () => expect(seatIds(container)).toContain("sentiment_analyst"),
      SLOW,
    );
    expect(container.querySelector('[data-seat][data-speaking="true"]')).toBe(
      null,
    );
    expect(container.querySelector('[data-part="bubble"]')).toBe(null);
    const waiting = screen.getByRole("complementary", {
      name: en.t("waitingArea"),
    });
    expect(waiting.querySelector('[data-role="sentiment_analyst"]')).toBe(null);
    const agenda = screen.getByRole("region", { name: en.t("agenda") });
    const states = [...agenda.querySelectorAll("li")].map((li) =>
      li.getAttribute("data-state"),
    );
    expect(states).not.toContain("now");
    expect(states[2]).toBe("done");
  });

  it("puts a compact stage strip above the transcript on a phone", async () => {
    mockWidth(390);
    const { container } = show();
    await pick("NVDA");

    const transcript = await screen.findByRole(
      "region",
      { name: en.t("transcript") },
      SLOW,
    );
    await waitFor(
      () =>
        expect(
          container.querySelector('section[data-compact="true"]'),
        ).not.toBe(null),
      SLOW,
    );
    const strip = container.querySelector(
      'section[data-compact="true"]',
    ) as HTMLElement;
    expect(container.querySelector("main")?.getAttribute("data-layout")).toBe(
      "strip",
    );
    expect(
      strip.compareDocumentPosition(transcript) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      screen.queryByRole("complementary", { name: en.t("waitingArea") }),
    ).toBe(null);
    fireEvent.click(
      screen.getByRole("button", {
        name: new RegExp(en.t("roomWaitingCount", { n: 1 })),
      }),
    );
    const waiting = screen.getByRole("complementary", {
      name: en.t("waitingArea"),
    });
    expect(waiting.getAttribute("data-compact")).toBe("true");
    expect(
      screen.getByRole("navigation", { name: en.t("roomAgendaStrip") }),
    ).toBeTruthy();
  });

  it("opens the running meeting by itself", async () => {
    mockWidth(1440);
    const { container } = show();
    await waitFor(
      () => expect(seatIds(container)).toContain("technical_analyst"),
      SLOW,
    );
    expect(
      container
        .querySelector("section[data-compact]")
        ?.getAttribute("aria-label"),
    ).toBe("NVDA · premarket");
  });

  it("keeps the three columns, narrower, between 1024 and 1279 px", async () => {
    mockWidth(1100);
    const { container } = show();
    await waitFor(
      () =>
        expect(
          container.querySelector('section[data-compact="false"]'),
        ).not.toBe(null),
      SLOW,
    );
    expect(container.querySelector("main")?.getAttribute("data-layout")).toBe(
      "medium",
    );
    const waiting = screen.getByRole("complementary", {
      name: en.t("waitingArea"),
    });
    expect(waiting.getAttribute("data-compact")).toBe("false");
  });

  it("scrolls only the transcript when a live event arrives", async () => {
    mockWidth(390);
    const intoView = vi.fn();
    Object.defineProperty(Element.prototype, "scrollIntoView", {
      value: intoView,
      configurable: true,
      writable: true,
    });
    const view = show();
    // the line shows in the transcript and in the speaker's bubble
    await screen.findAllByText("The trend is up.", undefined, SLOW);
    const main = view.container.querySelector("main") as HTMLElement;
    const scroller = view.container.querySelector(
      '[data-part="transcript-scroll"]',
    ) as HTMLElement;
    let scrolledTo = -1;
    Object.defineProperty(scroller, "scrollHeight", {
      get: () => 900,
      configurable: true,
    });
    Object.defineProperty(scroller, "scrollTop", {
      get: () => 0,
      set: (v: number) => {
        scrolledTo = v;
      },
      configurable: true,
    });
    const mainTop = vi.fn();
    Object.defineProperty(main, "scrollTop", {
      get: () => 0,
      set: mainTop,
      configurable: true,
    });

    const next = room();
    const live = next.events["m-live"] ?? [];
    const last = live[live.length - 1] as Event;
    next.events["m-live"] = [
      ...live,
      {
        ...last,
        seq: last.seq + 100,
        content: { text: "Volume confirms it." },
      },
    ];
    socket.room = next;
    view.rerender(<MeetingRoom onLoggedOut={() => {}} />);

    // the line shows in the transcript and in the speaker's bubble
    await screen.findAllByText("Volume confirms it.", undefined, SLOW);
    expect(scrolledTo).toBe(900);
    expect(intoView).not.toHaveBeenCalled();
    expect(mainTop).not.toHaveBeenCalled();
    // the stage strip is still in the room, above the transcript
    expect(
      view.container.querySelector('section[data-compact="true"]'),
    ).not.toBe(null);
    Reflect.deleteProperty(Element.prototype, "scrollIntoView");
  }, 20000);
});
