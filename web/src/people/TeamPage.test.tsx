import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConfigOverviewOut } from "../api/types.gen";
import TeamPage from "./TeamPage";

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  saveConfig: vi.fn(),
  configHistory: vi.fn(),
  rollback: vi.fn(),
  prompt: vi.fn(),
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
  ["technical_analyst", "Technical Analyst", "Reads charts."],
  ["bull_researcher", "Bull Researcher", "Argues the long case."],
  ["trader", "Trader", "Turns research into a rating."],
  ["conservative_risk", "Conservative Risk", "Says no early."],
  ["portfolio_manager", "Portfolio Manager", "Signs off."],
  ["execution", "Execution", "Sends orders."],
].map(([id = "", display_name = "", description = ""]) => ({
  id,
  display_name,
  description,
  kind: id === "execution" ? "code" : "llm",
  model: id === "execution" ? null : "claude-haiku-5-5",
  prompt: `prompts/${id}.md`,
  mcp_servers: [],
  skills: [],
}));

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
    mcp_servers: [],
    skills: [],
    role_ids: ROLES.map((r) => r.id),
    stage_kinds: [],
  },
};

const now = new Date().toISOString();

beforeEach(() => {
  mocks.config.mockReset().mockResolvedValue(OVERVIEW);
  mocks.attendance.mockReset().mockResolvedValue({
    core: [],
    max_analyst_invites: 3,
    deletable: [],
    kinds: [
      {
        kind: "premarket",
        pins: [],
        bench: [
          {
            id: "bull_researcher",
            display_name: "Bull Researcher",
            description: "",
            stage: "debate",
            group: "g",
          },
        ],
        history: [],
      },
    ],
  });
  mocks.roles.mockReset().mockResolvedValue({
    roles: [],
    meetings: {
      premarket: ["technical_analyst", "trader", "bull_researcher"],
    },
  });
  mocks.meetings.mockReset().mockResolvedValue([
    {
      meeting_id: "m1",
      kind: "premarket",
      status: "running",
      started_at: now,
      ended_at: null,
      symbols: ["NVDA"],
      trigger: "schedule",
    },
  ]);
  mocks.events.mockReset().mockResolvedValue([
    {
      at: now,
      content: { text: "Chart looks strong." },
      decision_id: null,
      meeting_id: "m1",
      parent_seq: null,
      sender: "technical_analyst",
      seq: 1,
      symbol: null,
      type: "speech",
    },
  ]);
  mocks.saveConfig.mockReset().mockResolvedValue({ kind: "saved" });
  mocks.configHistory.mockReset().mockResolvedValue([]);
  mocks.prompt.mockReset().mockImplementation(async (key: string) => ({
    key,
    text: "x",
    is_custom: false,
  }));
});

afterEach(cleanup);

function page(onNavigate = vi.fn()) {
  render(<TeamPage onNavigate={onNavigate} />);
  return onNavigate;
}

async function status(id: string): Promise<string> {
  const button = (await screen.findByText(id, {}, SLOW)).closest(
    "button",
  ) as HTMLElement;
  return (
    within(button).queryByText("In the meeting room") ??
    within(button).queryByText("Waiting at the door") ??
    within(button).getByText("Standing by")
  ).textContent as string;
}

describe("TeamPage", () => {
  it("keeps an uninvited bench role at the door and out of the count", async () => {
    page();
    expect(await status("Bull Researcher")).toBe("Waiting at the door");
    const live = screen.getByRole("region", { name: "Meeting room" });
    expect(await within(live).findByText("2 in the room")).toBeTruthy();
  });

  it("brings a pinned bench role into the room", async () => {
    const kind = (await mocks.attendance()).kinds[0];
    mocks.attendance.mockResolvedValue({
      core: [],
      max_analyst_invites: 3,
      deletable: [],
      kinds: [{ ...kind, pins: ["bull_researcher"] }],
    });
    page();
    expect(await status("Bull Researcher")).toBe("In the meeting room");
    const live = screen.getByRole("region", { name: "Meeting room" });
    expect(await within(live).findByText("3 in the room")).toBeTruthy();
  });

  it("brings a bench role into the room once the meeting shows them", async () => {
    mocks.events.mockResolvedValue([
      {
        at: now,
        content: { stage: "debate", roles: ["bull_researcher"] },
        decision_id: null,
        meeting_id: "m1",
        parent_seq: null,
        sender: "manager",
        seq: 2,
        symbol: null,
        type: "status",
      },
    ]);
    page();
    await waitFor(async () =>
      expect(await status("Bull Researcher")).toBe("In the meeting room"),
    );
  });

  it("lays the zones out in order with each role in its zone", async () => {
    page();
    await within(
      await screen.findByRole("region", { name: "Analysis" }),
    ).findByText("Technical Analyst", {}, SLOW);
    const names = [
      "Analysis",
      "Research",
      "Trading desk",
      "Risk",
      "Management",
      "Support",
    ];
    const zones = names.map((n) => screen.getByRole("region", { name: n }));
    const at = (i: number) => zones[i] as HTMLElement;
    for (let i = 1; i < zones.length; i++) {
      expect(
        at(i - 1).compareDocumentPosition(at(i)) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }
    const inZone = (zone: string, text: string) =>
      expect(
        within(screen.getByRole("region", { name: zone })).getByText(text),
      ).toBeTruthy();
    inZone("Analysis", "Technical Analyst");
    inZone("Research", "Bull Researcher");
    inZone("Trading desk", "Trader");
    inZone("Risk", "Conservative Risk");
    inZone("Management", "Portfolio Manager");
    inZone("Support", "Execution");
  });

  it("shows model, duty and status on each person", async () => {
    page();
    const trader = (await screen.findByText("Trader", {}, SLOW)).closest(
      "button",
    ) as HTMLElement;
    expect(within(trader).getByText("claude-haiku-5-5")).toBeTruthy();
    expect(
      within(trader).getByText("Turns research into a rating."),
    ).toBeTruthy();
    expect(within(trader).getByText("In the meeting room")).toBeTruthy();
  });

  it("dims people in the running meeting and parks the bench at the door", async () => {
    page();
    const analyst = (
      await within(
        await screen.findByRole("region", { name: "Analysis" }),
      ).findByText("Technical Analyst", {}, SLOW)
    ).closest("button") as HTMLElement;
    await waitFor(() =>
      expect(analyst.querySelector("svg")?.getAttribute("data-state")).toBe(
        "away",
      ),
    );
    expect(within(analyst).getByText("In the meeting room")).toBeTruthy();
    const bull = screen
      .getByText("Bull Researcher")
      .closest("button") as HTMLElement;
    expect(within(bull).getByText("Waiting at the door")).toBeTruthy();
    expect(bull.querySelector("svg")?.hasAttribute("data-state")).toBe(false);
    const execution = screen
      .getByText("Execution")
      .closest("button") as HTMLElement;
    expect(within(execution).getByText("Standing by")).toBeTruthy();
  });

  it("opens a role's card in a dialog", async () => {
    page();
    fireEvent.click(await screen.findByText("Trader", {}, SLOW));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Model")).toBeTruthy();
    expect(within(dialog).getByRole("region", { name: "Trader" })).toBeTruthy();
  });

  it("reaches add role, bulk model, attendance and history from the header", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    fireEvent.click(screen.getByRole("button", { name: "Add role" }));
    expect(
      within(await screen.findByRole("dialog")).getByRole("form", {
        name: "Add analyst role",
      }),
    ).toBeTruthy();
  });

  it("opens the bulk model, attendance and history tools", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    for (const [button, region] of [
      ["Change model for all", "Change model for all"],
      ["Attendance", "Attendance"],
    ] as const) {
      fireEvent.click(screen.getByRole("button", { name: button }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByRole("region", { name: region })).toBeTruthy();
      fireEvent.keyDown(window, { key: "Escape" });
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
    fireEvent.click(screen.getByRole("button", { name: "History" }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    await waitFor(() =>
      expect(mocks.configHistory).toHaveBeenCalledWith("roles"),
    );
  });

  it("saves the edited roles from the header", async () => {
    page();
    fireEvent.click(await screen.findByText("Trader", {}, SLOW));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Model"), {
      target: { value: "claude-sonnet-5-5" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save roles" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const [, values] = mocks.saveConfig.mock.calls[0] ?? [];
    const roles = (values as { roles: typeof ROLES }).roles;
    expect(roles.find((r) => r.id === "trader")?.model).toBe(
      "claude-sonnet-5-5",
    );
  });

  it("closes only the loosening dialog on Escape, not the drawer under it", async () => {
    mocks.saveConfig.mockResolvedValue({
      kind: "loosening",
      loosenings: [{ field: "x", old: "1", new: "2" }],
    });
    page();
    fireEvent.click(await screen.findByText("Trader", {}, SLOW));
    const drawer = await screen.findByRole("dialog");
    fireEvent.change(await within(drawer).findByLabelText("Model"), {
      target: { value: "claude-sonnet-5-5" },
    });
    fireEvent.click(within(drawer).getByRole("button", { name: "Save roles" }));
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(2));
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(1));
    expect(screen.getByLabelText("Model")).toBeTruthy();
  });

  it("shows the live meeting and today's feed and links to the room", async () => {
    const onNavigate = page();
    const live = await screen.findByRole(
      "region",
      { name: "Meeting room" },
      SLOW,
    );
    expect(await within(live).findByText("premarket")).toBeTruthy();
    expect(within(live).getByText("2 in the room")).toBeTruthy();
    const feed = screen.getByRole("region", { name: "Today" });
    expect(await within(feed).findByText("Chart looks strong.")).toBeTruthy();
    fireEvent.click(
      within(live).getByRole("button", { name: /Enter the meeting room/ }),
    );
    expect(onNavigate).toHaveBeenCalledWith("room");
  });
});
