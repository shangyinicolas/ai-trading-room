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
  HorizonStats,
  ProposalOut,
  ReflectionOut,
  ReflectionsOut,
  TrackRecord,
} from "../api/types.gen";
import { GrowthBanner } from "./GrowthNav";
import { GrowthPage } from "./GrowthPage";
import { TrackRecordSection } from "./TrackRecord";

const mocks = vi.hoisted(() => ({
  reflections: vi.fn(),
  trackRecord: vi.fn(),
  strategies: vi.fn(),
  costs: vi.fn(),
  startReflection: vi.fn(),
  acceptProposal: vi.fn(),
  rejectProposal: vi.fn(),
  deleteLesson: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

const SLOW = { timeout: 5000 };

const PROMPT: ProposalOut = {
  proposal_id: 7,
  kind: "prompt",
  role_id: "news_analyst",
  reason: "three rumour mistakes",
  status: "pending",
  result: null,
  prompt_text: "line one\nflag rumours\nline three",
  current_prompt: "line one\nline three",
  model: null,
  current_model: "claude-haiku-5-5",
  display_name: null,
  description: null,
};

const DONE: ReflectionOut = {
  reflection_id: 2,
  trigger: "manual",
  status: "done",
  started_at: "2026-11-27T21:30:00Z",
  finished_at: "2026-11-27T21:31:00Z",
  headline: "Rumours cost us",
  summary: "The news analyst took a rumour as fact.",
  interviews: [
    {
      role_id: "news_analyst",
      meeting_id: "m-1",
      what: "took a rumour as fact",
      turns: [
        { speaker: "coach", text: "Why did you trust it?" },
        { speaker: "news_analyst", text: "Only one source." },
      ],
      error: null,
    },
  ],
  lesson_changes: [
    {
      action: "add",
      role_id: "news_analyst",
      lesson_id: 1,
      text: "Treat single-source rumours as unconfirmed.",
    },
  ],
  notes: [],
  proposals: [
    PROMPT,
    {
      ...PROMPT,
      proposal_id: 8,
      kind: "model",
      role_id: "trader",
      status: "stale",
      result: "changed since the coach proposed this",
      prompt_text: null,
      current_prompt: null,
      model: "claude-sonnet-5-5",
    },
  ],
  error: null,
};

const FAILED: ReflectionOut = {
  ...DONE,
  reflection_id: 1,
  status: "failed",
  headline: null,
  summary: null,
  interviews: [],
  lesson_changes: [],
  proposals: [],
  error: "RuntimeError: model down",
};

function data(overrides: Partial<ReflectionsOut> = {}): ReflectionsOut {
  return {
    available: true,
    reason: null,
    running: false,
    pending: 1,
    reflections: [DONE, FAILED],
    roles: [
      {
        role_id: "news_analyst",
        display_name: "News Analyst",
        lessons: [
          {
            lesson_id: 1,
            text: "Treat single-source rumours as unconfirmed.",
            created_at: "2026-11-27T21:31:00Z",
          },
        ],
        limit: 5,
        prompt_chars: 1234,
      },
    ],
    symbol_lessons: [
      {
        lesson_id: 7,
        symbol: "NVDA",
        text: "Guidance beats lifted the stock only on the next session.",
        created_at: "2026-11-27T21:31:00Z",
      },
    ],
    ...overrides,
  };
}

function page() {
  return render(<GrowthPage />);
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

beforeEach(() => {
  mocks.reflections.mockReset().mockResolvedValue(data());
  mocks.trackRecord.mockReset().mockResolvedValue({ record: null });
  mocks.costs.mockReset().mockReturnValue(new Promise(() => {}));
  mocks.strategies.mockReset().mockResolvedValue({ snapshot: null });
  mocks.startReflection.mockReset().mockResolvedValue({ reflection_id: 3 });
  mocks.acceptProposal.mockReset().mockResolvedValue({
    ...PROMPT,
    status: "accepted",
  });
  mocks.rejectProposal.mockReset().mockResolvedValue({
    ...PROMPT,
    status: "rejected",
  });
  mocks.deleteLesson.mockReset().mockResolvedValue(undefined);
});

describe("growth page", () => {
  it("renders cards and folds interviews", async () => {
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    expect(within(card).getByText(/Reflection #2/)).toBeTruthy();
    const log = within(card)
      .getByText(/^Interview log/)
      .closest("details");
    expect(log?.open).toBe(false);
    expect(within(card).getByText("Why did you trust it?")).toBeTruthy();
    expect(
      within(card).getAllByText(/Treat single-source rumours/).length,
    ).toBeGreaterThan(0);
    expect(within(card).getByText(/Out of date/)).toBeTruthy();
    expect(screen.getByText(/model down/)).toBeTruthy();
  });

  it("accepts and declines a proposal", async () => {
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    fireEvent.click(within(card).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(mocks.acceptProposal).toHaveBeenCalledWith(7));
    await waitFor(() => expect(mocks.reflections).toHaveBeenCalledTimes(2));
    fireEvent.click(within(card).getByRole("button", { name: "Decline" }));
    await waitFor(() => expect(mocks.rejectProposal).toHaveBeenCalledWith(7));
  });

  it("shows an accept refusal", async () => {
    mocks.acceptProposal.mockRejectedValue(
      new Error("proposal 7 is out of date"),
    );
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    fireEvent.click(within(card).getByRole("button", { name: "Accept" }));
    expect(await within(card).findByText(/out of date/, {}, SLOW)).toBeTruthy();
  });

  it("shows what a new analyst and a model change are", async () => {
    mocks.reflections.mockResolvedValue(
      data({
        reflections: [
          {
            ...DONE,
            proposals: [
              {
                ...PROMPT,
                proposal_id: 9,
                kind: "add_role",
                role_id: "macro_analyst",
                display_name: "Macro Analyst",
                description: "Rates and the dollar.",
                model: "claude-haiku-5-5",
                prompt_text: "You are the macro analyst.",
                current_prompt: null,
              },
              {
                ...PROMPT,
                proposal_id: 10,
                kind: "model",
                role_id: "trader",
                model: "claude-sonnet-5-5",
                current_model: "claude-haiku-5-5",
                prompt_text: null,
                current_prompt: null,
              },
            ],
          },
        ],
      }),
    );
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    expect(within(card).getByText("You are the macro analyst.")).toBeTruthy();
    expect(within(card).getByText(/Rates and the dollar/)).toBeTruthy();
    expect(
      within(card).getByText(/claude-haiku-5-5 → claude-sonnet-5-5/),
    ).toBeTruthy();
  });

  it("shows a lesson that waits for approval and what it replaces", async () => {
    mocks.reflections.mockResolvedValue(
      data({
        reflections: [
          {
            ...DONE,
            proposals: [
              {
                ...PROMPT,
                proposal_id: 11,
                kind: "lesson",
                role_id: "portfolio_manager",
                prompt_text: null,
                current_prompt: null,
                lesson_text: "Hold until the stop breaks.",
                replaced_text: "Cut below the 20-day average.",
              },
            ],
          },
        ],
      }),
    );
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    expect(
      within(card).getByText(/A lesson for .* \(waits for you\)/),
    ).toBeTruthy();
    expect(within(card).getByText("Hold until the stop breaks.")).toBeTruthy();
    expect(
      within(card).getByText("Replaces: Cut below the 20-day average."),
    ).toBeTruthy();
  });

  it("shows the prompt diff", async () => {
    page();
    const card = await screen.findByRole(
      "article",
      { name: /Rumours cost us/ },
      SLOW,
    );
    expect(within(card).getByText("+ flag rumours")).toBeTruthy();
    expect(within(card).getByText("line one")).toBeTruthy();
  });

  it("reflect now disables while running and polls", async () => {
    mocks.reflections
      .mockResolvedValueOnce(data())
      .mockResolvedValueOnce(data({ running: true }))
      .mockResolvedValue(data());
    page();
    const button = await screen.findByRole(
      "button",
      { name: "Reflect now" },
      SLOW,
    );
    fireEvent.click(button);
    await waitFor(() => expect(mocks.startReflection).toHaveBeenCalled());
    expect(
      await screen.findByRole("button", { name: "Reflecting…" }, SLOW),
    ).toHaveProperty("disabled", true);
    await waitFor(
      () => expect(mocks.reflections.mock.calls.length).toBeGreaterThan(2),
      { timeout: 6000 },
    );
  }, 10000);

  it("shows a start refusal", async () => {
    mocks.startReflection.mockRejectedValue(
      new Error("daily LLM budget reached (5.00 USD)"),
    );
    page();
    fireEvent.click(
      await screen.findByRole("button", { name: "Reflect now" }, SLOW),
    );
    expect(await screen.findByText(/budget reached/, {}, SLOW)).toBeTruthy();
  });

  it("shows the unavailable reason", async () => {
    mocks.reflections.mockResolvedValue(
      data({ available: false, reason: "no coach role: add one" }),
    );
    page();
    expect(await screen.findByText(/no coach role/, {}, SLOW)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reflect now" })).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("deletes a lesson", async () => {
    page();
    const roles = await screen.findByRole(
      "region",
      { name: "What each role reads" },
      SLOW,
    );
    expect(within(roles).getByText("1/5")).toBeTruthy();
    fireEvent.click(
      within(roles).getByRole("button", { name: "Delete lesson" }),
    );
    await waitFor(() => expect(mocks.deleteLesson).toHaveBeenCalledWith(1));
  });

  it("lists stock lessons with the symbol and deletes one", async () => {
    page();
    const stocks = await screen.findByRole(
      "region",
      { name: "Lessons on stocks" },
      SLOW,
    );
    expect(within(stocks).getByText("NVDA")).toBeTruthy();
    expect(within(stocks).getByText(/Guidance beats lifted/)).toBeTruthy();
    fireEvent.click(
      within(stocks).getByRole("button", { name: "Delete lesson" }),
    );
    await waitFor(() => expect(mocks.deleteLesson).toHaveBeenCalledWith(7));
  });

  it("hides the stock lessons section when there are none", async () => {
    mocks.reflections.mockResolvedValue(data({ symbol_lessons: [] }));
    page();
    await screen.findByRole("region", { name: "What each role reads" }, SLOW);
    expect(
      screen.queryByRole("region", { name: "Lessons on stocks" }),
    ).toBeNull();
  });

  it("shows the page text", async () => {
    page();
    expect(
      await screen.findByRole("button", { name: "Reflect now" }, SLOW),
    ).toBeTruthy();
    expect(await screen.findByText(/Reflection #2/, {}, SLOW)).toBeTruthy();
    expect(screen.getByText(/^Interview log/)).toBeTruthy();
  });
});

describe("growth nav", () => {
  it("shows the banner and opens the page", () => {
    const open = vi.fn();
    render(<GrowthBanner pending={2} onOpen={open} />);
    fireEvent.click(screen.getByText(/The coach has 2 proposals for you/));
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("hides the banner with nothing pending", () => {
    render(<GrowthBanner pending={0} onOpen={() => {}} />);
    expect(screen.queryByText(/The coach has/)).toBeNull();
  });
});

function stats(days: number, over: Partial<HorizonStats> = {}): HorizonStats {
  return {
    horizon_days: days,
    directional: 10,
    hits: 6,
    hit_rate: 0.6,
    matured: 10,
    mean_bull_rel: 0.03,
    mean_bear_rel: -0.01,
    spread: 0.04,
    ic: 0.123,
    enough: true,
    ...over,
  };
}

const RECORD: TrackRecord = {
  computed_at: "2026-12-16T08:00:00Z",
  horizons: [1, 5, 20],
  min_sample: 8,
  price_source: "test",
  skipped_symbols: [],
  roles: [
    {
      role_id: "news_analyst",
      kind: "analyst",
      calls: 12,
      horizons: [stats(1, { hit_rate: 0.45 }), stats(5), stats(20)],
      symbols: [
        {
          symbol: "NVDA",
          calls: 2,
          horizons: [
            stats(1, { hit_rate: 0.51 }),
            stats(5, { hit_rate: 0.51 }),
            stats(20, { hit_rate: 0.51 }),
          ],
          outcomes: [
            {
              meeting_id: "m-1",
              made_at: "2026-12-01T00:00:00Z",
              entry_day: "2026-12-02",
              label: "bullish",
              signal: 1,
              returns: [0.01, 0.02, null],
              relative: [0.005, 0.015, null],
            },
          ],
        },
      ],
    },
    {
      role_id: "trader",
      kind: "decider",
      calls: 2,
      horizons: [
        stats(1, { hit_rate: 0.7 }),
        stats(5, { enough: false, hit_rate: 0.7 }),
        stats(20, { hit_rate: 0.7 }),
      ],
      symbols: [],
    },
  ],
};

function section(record: TrackRecord | null) {
  return render(
    <TrackRecordSection
      record={record}
      names={{ news_analyst: "News Analyst" }}
    />,
  );
}

describe("track record", () => {
  it("shows a role row with hit rate for the chosen horizon", () => {
    section(RECORD);
    expect(screen.getByText("News Analyst")).toBeTruthy();
    expect(screen.getByText(/60%/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "1d" }));
    expect(screen.getByText(/45%/)).toBeTruthy();
    expect(screen.queryByText(/60%/)).toBeNull();
  });

  it("greys out the metrics of a role with too few samples", () => {
    section(RECORD);
    const label = screen.getByText("Too few samples");
    expect(label.className).not.toContain("opacity-50");
    const row = screen.getByText("trader").closest("li") as HTMLElement;
    expect(row.className).not.toContain("opacity-50");
    expect(
      within(row).getByText(/Hit rate/).parentElement?.className,
    ).toContain("opacity-50");
  });

  it("shows the symbol's own stats for the chosen horizon", () => {
    const [role] = RECORD.roles;
    const [nvda] = role?.symbols ?? [];
    if (!role || !nvda) throw new Error("fixture");
    const record: TrackRecord = {
      ...RECORD,
      roles: [
        {
          ...role,
          symbols: [
            {
              ...nvda,
              horizons: [
                stats(1),
                stats(5, { hit_rate: 0.33, enough: false, ic: null }),
                stats(20),
              ],
            },
          ],
        },
      ],
    };
    section(record);
    const row = screen.getByText("NVDA").closest("summary") as HTMLElement;
    expect(within(row).getByText(/33%/)).toBeTruthy();
    expect(within(row).getByText("Too few samples")).toBeTruthy();
    expect(
      within(row).getByText(/Hit rate/).parentElement?.className,
    ).toContain("opacity-50");
    expect(within(row).getByText(/IC -/)).toBeTruthy();
  });

  it("shows not matured at 20 days and a number at 5 days", () => {
    section(RECORD);
    expect(screen.queryByText("Not matured")).toBeNull();
    expect(screen.getAllByText(/\+1\.5%/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "20d" }));
    expect(screen.getAllByText("Not matured").length).toBeGreaterThan(0);
    expect(screen.queryByText(/\+1\.5%/)).toBeNull();
  });

  it("marks calls right or wrong by signal against return", () => {
    const outcome = (signal: number, rel: number) => ({
      meeting_id: `m${signal}${rel}`,
      made_at: "2026-12-01T00:00:00Z",
      entry_day: "2026-12-02",
      label: "x",
      signal,
      returns: [rel],
      relative: [rel],
    });
    const record: TrackRecord = {
      ...RECORD,
      horizons: [5],
      roles: [
        {
          role_id: "news_analyst",
          kind: "analyst",
          calls: 3,
          horizons: [stats(5)],
          symbols: [
            {
              symbol: "AAA",
              calls: 3,
              horizons: [stats(5)],
              outcomes: [
                outcome(-1, -0.02),
                outcome(1, -0.03),
                outcome(0, 0.01),
              ],
            },
          ],
        },
      ],
    };
    section(record);
    expect(screen.getAllByLabelText(/^Right [+-]/)).toHaveLength(1);
    expect(screen.getAllByLabelText(/^Wrong [+-]/)).toHaveLength(1);
    expect(screen.getByLabelText(/^Right -2\.0%/)).toBeTruthy();
    expect(screen.getByLabelText(/^Wrong -3\.0%/)).toBeTruthy();
  });

  it("shows the hit rate interval and none for old snapshots", () => {
    const withInterval = (over: Partial<HorizonStats>) => ({
      ...RECORD,
      roles: RECORD.roles.slice(0, 1).map((r) => ({
        ...r,
        horizons: [stats(5, over)],
        symbols: [],
      })),
    });
    section(withInterval({ hit_low: 0.25, hit_high: 0.88 }));
    expect(screen.getByText(/60% \(25% to 88%\)/)).toBeTruthy();
    cleanup();
    section(withInterval({}));
    expect(screen.queryByText(/% to /)).toBeNull();
  });

  it("tells missing data from pending and treats no status as pending", () => {
    const outcome = (id: string, status?: string[]) => ({
      meeting_id: id,
      made_at: "2026-12-01T00:00:00Z",
      entry_day: `2026-12-0${id}`,
      label: "x",
      signal: 1,
      returns: [null],
      relative: [null],
      ...(status ? { status } : {}),
    });
    const [role] = RECORD.roles;
    if (!role) throw new Error("fixture");
    section({
      ...RECORD,
      horizons: [5],
      roles: [
        {
          ...role,
          horizons: [stats(5)],
          symbols: [
            {
              symbol: "AAA",
              calls: 3,
              horizons: [stats(5)],
              outcomes: [
                outcome("1", ["missing"]),
                outcome("2", ["pending"]),
                outcome("3"),
              ],
            },
          ],
        },
      ],
    });
    expect(screen.getAllByText("No data")).toHaveLength(1);
    expect(screen.getAllByText("Not matured")).toHaveLength(2);
  });

  it("shows the period line only when both days are present", () => {
    section({
      ...RECORD,
      first_entry_day: "2026-11-02",
      last_entry_day: "2026-12-10",
    });
    expect(screen.getByText("Period 2026-11-02 to 2026-12-10")).toBeTruthy();
    cleanup();
    section({ ...RECORD, first_entry_day: null, last_entry_day: null });
    expect(screen.queryByText(/^Period /)).toBeNull();
    cleanup();
    section(RECORD);
    expect(screen.queryByText(/^Period /)).toBeNull();
  });

  it("gives each role a verdict against a coin flip from its interval", () => {
    const [news, trader] = RECORD.roles;
    if (!news || !trader) throw new Error("fixture");
    section({
      ...RECORD,
      roles: [
        {
          ...news,
          horizons: [stats(5, { hit_low: 0.52, hit_high: 0.71 })],
        },
        {
          ...trader,
          horizons: [stats(5, { hit_low: 0.2, hit_high: 0.45 })],
        },
        {
          ...trader,
          role_id: "bull_researcher",
          horizons: [stats(5, { hit_low: 0.4, hit_high: 0.6 })],
        },
      ],
    });
    const verdict = (name: string) =>
      (screen.getByText(name).closest("li") as HTMLElement).querySelector(
        "[data-verdict]",
      )?.textContent;
    expect(verdict("News Analyst")).toBe("Clearly better than a coin flip");
    expect(verdict("trader")).toBe("Clearly worse than a coin flip");
    expect(verdict("bull researcher")).toBe("Too early to tell");
    expect(
      screen.getByRole("img", {
        name: "Right 60%, likely between 52% and 71%",
      }),
    ).toBeTruthy();
  });

  it("gives no verdict with too few samples or no interval", () => {
    section(RECORD);
    const row = screen.getByText("trader").closest("li") as HTMLElement;
    expect(row.querySelector("[data-verdict]")?.textContent).toBe(
      "Too early to tell",
    );
    expect(screen.getByRole("img", { name: "Right 60%" })).toBeTruthy();
  });

  it("counts scored, pending and missing calls for the horizon", () => {
    section(RECORD);
    expect(
      screen.getByText("Scored calls").parentElement?.textContent,
    ).toContain("20");
    fireEvent.click(screen.getByRole("button", { name: "20d" }));
    expect(
      screen.getByText("Waiting for the result").parentElement?.textContent,
    ).toContain("1");
  });

  it("shows the empty message when there is no snapshot", () => {
    section(null);
    expect(
      screen.getByText("No track record yet, it is computed after the close"),
    ).toBeTruthy();
  });

  it("shows a load failure inside the section only", async () => {
    mocks.trackRecord.mockRejectedValue(new Error("boom track"));
    page();
    expect(await screen.findByText(/boom track/, {}, SLOW)).toBeTruthy();
    expect(
      await screen.findByRole("article", { name: /Rumours cost us/ }, SLOW),
    ).toBeTruthy();
  });
});
