import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AttendanceOut, ConfigOverviewOut } from "../api/types.gen";
import TeamPage from "../people/TeamPage";

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  saveConfig: vi.fn(),
  configHistory: vi.fn(),
  rollback: vi.fn(),
  prompt: vi.fn(),
  savePrompt: vi.fn(),
  restorePrompt: vi.fn(),
  attendance: vi.fn(),
  setPins: vi.fn(),
  addRole: vi.fn(),
  deleteRole: vi.fn(),
  roles: vi.fn(),
  meetings: vi.fn(),
  events: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

const SLOW = { timeout: 5000 };

const ROLES = [
  {
    id: "trader",
    display_name: "Trader",
    kind: "llm",
    model: "claude-haiku-5-5",
    prompt: "prompts/trader.md",
    description: "Turns research into a rating.",
  },
  {
    id: "news_analyst",
    display_name: "News Analyst",
    kind: "llm",
    model: "claude-haiku-5-5",
    prompt: "prompts/news_analyst.md",
    description: "Reads the news.",
  },
];

const OVERVIEW: ConfigOverviewOut = {
  groups: [
    {
      name: "roles",
      editable: true,
      applies: ["next_meeting"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {},
      values: { roles: ROLES },
    },
  ],
  secrets: [],
  options: {
    models: ["claude-haiku-5-5", "claude-sonnet-5-5"],
    model_providers: {
      "claude-haiku-5-5": "anthropic",
      "claude-sonnet-5-5": "anthropic",
    },
    mcp_servers: ["market-data", "news"],
    skills: [],
    role_ids: ["trader", "news_analyst"],
    stage_kinds: [],
  },
};

const REVIEW = {
  meeting_id: "m-1",
  created_at: "2026-11-29T12:00:00Z",
  summary: "done",
  useful: ["news_analyst"],
  not_needed: [],
  next_invites: ["news_analyst"],
  reason: "earnings week",
};

const ATTENDANCE: AttendanceOut = {
  core: [
    "manager",
    "research_manager",
    "trader",
    "portfolio_manager",
    "technical_analyst",
  ],
  max_analyst_invites: 3,
  deletable: ["news_analyst"],
  kinds: [
    {
      kind: "premarket",
      bench: [
        {
          id: "news_analyst",
          display_name: "News Analyst",
          description: "Reads the news.",
          stage: "analysts",
          group: false,
        },
        {
          id: "bull_researcher",
          display_name: "Bull Researcher",
          description: "Argues for.",
          stage: "debate",
          group: true,
        },
        {
          id: "bear_researcher",
          display_name: "Bear Researcher",
          description: "Argues against.",
          stage: "debate",
          group: true,
        },
      ],
      pins: [],
      review: REVIEW,
      history: [REVIEW],
    },
    { kind: "lite", bench: [], pins: [], review: null, history: [] },
  ],
};

function page() {
  return render(<TeamPage onNavigate={() => {}} />);
}

afterEach(cleanup);

/** Click a person on the team floor; their editor opens in a dialog. */
async function openRole(name: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByText(name, {}, SLOW));
  return await screen.findByRole("dialog");
}

/** Open one of the header tools (add role, bulk model, attendance...). */
async function openTool(name: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name }, SLOW));
  return await screen.findByRole("dialog");
}

beforeEach(() => {
  mocks.roles.mockReset().mockResolvedValue({ roles: [], meetings: {} });
  mocks.meetings.mockReset().mockResolvedValue([]);
  mocks.events.mockReset().mockResolvedValue([]);
  mocks.config.mockReset().mockResolvedValue(OVERVIEW);
  mocks.saveConfig.mockReset().mockResolvedValue({ kind: "saved" });
  mocks.configHistory.mockReset().mockResolvedValue([]);
  mocks.prompt.mockReset().mockImplementation(async (key: string) => ({
    key,
    text: `default ${key}`,
    is_custom: false,
  }));
  mocks.attendance.mockReset().mockResolvedValue(ATTENDANCE);
  mocks.setPins
    .mockReset()
    .mockImplementation(async (kind: string, roles: string[]) => ({
      ...ATTENDANCE.kinds[0],
      kind,
      pins: roles,
    }));
  mocks.addRole.mockReset().mockResolvedValue({ kind: "saved" });
  mocks.deleteRole.mockReset().mockResolvedValue({ kind: "saved" });
});

describe("attendance panel", () => {
  it("shows the core roles locked and the manager's suggestion", async () => {
    page();
    const dialog = await openTool("Attendance");
    const panel = within(dialog).getByRole("region", { name: "Attendance" });
    expect(within(panel).getByText("research manager")).toBeTruthy();
    expect(within(panel).getByText(/earnings week/)).toBeTruthy();
    expect(within(panel).getAllByText("News Analyst").length).toBeGreaterThan(
      0,
    );
  });

  it("ticks a whole debate group and saves the pins", async () => {
    page();
    const dialog = await openTool("Attendance");
    const panel = within(dialog).getByRole("region", { name: "Attendance" });
    const premarket = within(panel).getByRole("group", { name: "premarket" });
    fireEvent.click(within(premarket).getByLabelText(/Bull Researcher/));
    expect(
      (within(premarket).getByLabelText(/Bear Researcher/) as HTMLInputElement)
        .checked,
    ).toBe(true);
    fireEvent.click(
      within(premarket).getByRole("button", { name: "Save pinned roles" }),
    );
    await waitFor(
      () =>
        expect(mocks.setPins).toHaveBeenCalledWith("premarket", [
          "bull_researcher",
          "bear_researcher",
        ]),
      SLOW,
    );
  });

  it("names the panel", async () => {
    page();
    const dialog = await openTool("Attendance");
    expect(
      within(dialog).getByRole("region", { name: "Attendance" }),
    ).toBeTruthy();
  });
});

describe("adding and deleting roles", () => {
  it("adds an analyst role and reloads", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Add role");
    const form = within(dialog).getByRole("form", { name: "Add analyst role" });
    fireEvent.change(within(form).getByLabelText("Role id"), {
      target: { value: "macro_analyst" },
    });
    fireEvent.change(within(form).getByLabelText("Display name"), {
      target: { value: "Macro Analyst" },
    });
    fireEvent.change(within(form).getByLabelText("Description"), {
      target: { value: "Rates and the dollar." },
    });
    fireEvent.change(within(form).getByLabelText("Prompt"), {
      target: { value: "You are the macro analyst." },
    });
    fireEvent.click(within(form).getByRole("button", { name: "news" }));
    fireEvent.click(within(form).getByRole("button", { name: "Create role" }));
    await waitFor(() => expect(mocks.addRole).toHaveBeenCalled(), SLOW);
    expect(mocks.addRole.mock.calls[0]?.[0]).toEqual({
      id: "macro_analyst",
      display_name: "Macro Analyst",
      description: "Rates and the dollar.",
      model: "claude-haiku-5-5",
      prompt_text: "You are the macro analyst.",
      mcp_servers: ["news"],
      skills: [],
    });
    await waitFor(() => expect(mocks.config).toHaveBeenCalledTimes(2), SLOW);
  });

  it("shows errors from a refused new role", async () => {
    mocks.addRole.mockResolvedValue({
      kind: "invalid",
      errors: [{ field: "roles.2.id", message: "bad id" }],
    });
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Add role");
    const form = within(dialog).getByRole("form", { name: "Add analyst role" });
    fireEvent.change(within(form).getByLabelText("Role id"), {
      target: { value: "Bad" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Create role" }));
    expect(await within(form).findByText(/bad id/, {}, SLOW)).toBeTruthy();
  });

  it("deletes only deletable roles, after a confirmation", async () => {
    page();
    const dialog = await openRole("News Analyst");
    const news = within(dialog).getByRole("region", { name: "News Analyst" });
    await waitFor(
      () =>
        expect(
          within(news).getByRole("button", { name: "Delete role" }),
        ).toBeTruthy(),
      SLOW,
    );
    fireEvent.click(within(news).getByRole("button", { name: "Delete role" }));
    expect(mocks.deleteRole).not.toHaveBeenCalled();
    fireEvent.click(
      within(news).getByRole("button", { name: "Confirm delete" }),
    );
    await waitFor(
      () => expect(mocks.deleteRole).toHaveBeenCalledWith("news_analyst"),
      SLOW,
    );
  });

  it("edits a role's description", async () => {
    page();
    const trader = await openRole("Trader");
    fireEvent.change(within(trader).getByLabelText("Description"), {
      target: { value: "Decides." },
    });
    fireEvent.click(within(trader).getByRole("button", { name: "Save roles" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const values = mocks.saveConfig.mock.calls[0]?.[1] as {
      roles: typeof ROLES;
    };
    expect(values.roles[0]?.description).toBe("Decides.");
  });
});
