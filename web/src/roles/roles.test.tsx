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
    mcp_servers: ["market-data"],
    skills: [],
  },
  {
    id: "research_manager",
    display_name: "Research Manager",
    kind: "llm",
    model: "claude-sonnet-5-5",
    prompt: "prompts/research_manager.md",
    mcp_servers: [],
    skills: [],
  },
  { id: "execution", display_name: "Execution", kind: "code" },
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
    models: ["claude-haiku-5-5", "claude-sonnet-5-5", "gpt-6-luna"],
    model_providers: {
      "claude-haiku-5-5": "anthropic",
      "claude-sonnet-5-5": "anthropic",
      "gpt-6-luna": "openai",
    },
    mcp_servers: ["market-data", "news", "broker-readonly", "broker-trading"],
    skills: ["technical-indicators"],
    role_ids: ["trader", "research_manager", "execution"],
    stage_kinds: [],
  },
};

function card(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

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
  mocks.attendance.mockReset().mockResolvedValue({
    core: [],
    max_analyst_invites: 3,
    deletable: [],
    kinds: [],
  });
  mocks.saveConfig.mockReset().mockResolvedValue({ kind: "saved" });
  mocks.configHistory.mockReset().mockResolvedValue([]);
  mocks.prompt.mockReset().mockImplementation(async (key: string) => ({
    key,
    text: `default ${key}`,
    is_custom: key === "trader",
  }));
  mocks.restorePrompt.mockReset().mockImplementation(async (key: string) => ({
    key,
    text: `repo ${key}`,
    is_custom: false,
  }));
});

describe("roles on the team page", () => {
  it("saves the whole roles list with the one changed model", async () => {
    page();
    const dialog = await openRole("Trader");
    const select = within(card("Trader")).getByLabelText("Model");
    fireEvent.change(select, { target: { value: "claude-sonnet-5-5" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save roles" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const [name, values, confirm] = mocks.saveConfig.mock.calls[0] ?? [];
    expect(name).toBe("roles");
    expect(confirm).toBe(false);
    const roles = (values as { roles: typeof ROLES }).roles;
    expect(roles).toHaveLength(3);
    expect(roles[0]?.model).toBe("claude-sonnet-5-5");
    expect(roles[1]).toEqual(ROLES[1]);
  });

  it("never offers broker-trading to an LLM role", async () => {
    page();
    await openRole("Trader");
    const trader = card("Trader");
    expect(within(trader).getByRole("button", { name: "news" })).toBeTruthy();
    expect(
      within(trader).queryByRole("button", { name: "broker-trading" }),
    ).toBeNull();
  });

  it("toggles a data tool on", async () => {
    page();
    await openRole("Trader");
    const news = within(card("Trader")).getByRole("button", { name: "news" });
    expect(news.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(news);
    expect(news.getAttribute("aria-pressed")).toBe("true");
  });

  it("restores the default prompt", async () => {
    page();
    await openRole("Trader");
    const trader = card("Trader");
    await within(trader).findByDisplayValue("default trader", {}, SLOW);
    fireEvent.click(
      within(trader).getByRole("button", { name: "Restore default prompt" }),
    );
    expect(
      await within(trader).findByDisplayValue("repo trader", {}, SLOW),
    ).toBeTruthy();
    expect(mocks.restorePrompt).toHaveBeenCalledWith("trader");
  });

  it("saves an edited prompt", async () => {
    mocks.savePrompt.mockResolvedValue({
      key: "trader",
      text: "mine",
      is_custom: true,
    });
    page();
    await openRole("Trader");
    const trader = card("Trader");
    const box = await within(trader).findByDisplayValue(
      "default trader",
      {},
      SLOW,
    );
    fireEvent.change(box, { target: { value: "mine" } });
    fireEvent.click(
      within(trader).getByRole("button", { name: "Save prompt" }),
    );
    await waitFor(
      () => expect(mocks.savePrompt).toHaveBeenCalledWith("trader", "mine"),
      SLOW,
    );
  });

  it("shows the code role without inputs", async () => {
    page();
    const dialog = await openRole("Execution");
    const execution = within(dialog).getByRole("region", { name: "Execution" });
    expect(within(execution).queryByRole("textbox")).toBeNull();
    expect(within(execution).queryByRole("combobox")).toBeNull();
    expect(within(execution).getByText(/Code role/)).toBeTruthy();
  });

  it("puts the list review prompt on the research manager card", async () => {
    page();
    const dialog = await openRole("Research Manager");
    const manager = within(dialog).getByRole("region", {
      name: "Research Manager",
    });
    expect(
      await within(manager).findByDisplayValue("default list_review", {}, SLOW),
    ).toBeTruthy();
    expect(within(manager).getByText("List review prompt")).toBeTruthy();
  });

  it("changes the model of every LLM role in one save", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Change model for all");
    const bulk = within(dialog).getByRole("region", {
      name: "Change model for all",
    });
    const model = within(bulk).getByLabelText("New model");
    expect(within(model).getByRole("group", { name: "OpenAI" })).toBeTruthy();
    fireEvent.change(model, { target: { value: "gpt-6-luna" } });
    expect(
      within(bulk).queryByRole("checkbox", { name: "Execution" }),
    ).toBeNull();
    fireEvent.click(
      within(bulk).getByRole("button", { name: "Apply and save" }),
    );
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const [name, values] = mocks.saveConfig.mock.calls[0] ?? [];
    expect(name).toBe("roles");
    const roles = (values as { roles: typeof ROLES }).roles;
    expect(roles.map((r) => r.model)).toEqual([
      "gpt-6-luna",
      "gpt-6-luna",
      undefined,
    ]);
  });

  it("changes the model of the ticked roles only", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Change model for all");
    const bulk = within(dialog).getByRole("region", {
      name: "Change model for all",
    });
    fireEvent.change(within(bulk).getByLabelText("New model"), {
      target: { value: "gpt-6-luna" },
    });
    fireEvent.click(within(bulk).getByRole("checkbox", { name: "Trader" }));
    fireEvent.click(
      within(bulk).getByRole("button", { name: "Apply and save" }),
    );
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const [, values] = mocks.saveConfig.mock.calls[0] ?? [];
    const roles = (values as { roles: typeof ROLES }).roles;
    expect(roles[0]?.model).toBe("claude-haiku-5-5");
    expect(roles[1]?.model).toBe("gpt-6-luna");
  });

  it("waits for other unsaved edits before a bulk change", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Change model for all");
    const bulk = within(dialog).getByRole("region", {
      name: "Change model for all",
    });
    fireEvent.change(within(bulk).getByLabelText("New model"), {
      target: { value: "gpt-6-luna" },
    });
    let apply = within(bulk).getByRole("button", { name: "Apply and save" });
    expect((apply as HTMLButtonElement).disabled).toBe(false);
    fireEvent.keyDown(window, { key: "Escape" });
    const trader = await openRole("Trader");
    fireEvent.change(within(trader).getByLabelText("Model"), {
      target: { value: "claude-sonnet-5-5" },
    });
    fireEvent.keyDown(window, { key: "Escape" });
    await openTool("Change model for all");
    apply = within(
      screen.getByRole("region", { name: "Change model for all" }),
    ).getByRole("button", { name: "Apply and save" });
    expect((apply as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Save or undo the other changes/)).toBeTruthy();
    fireEvent.click(apply);
    expect(mocks.saveConfig).not.toHaveBeenCalled();
  });

  it("does not apply without a model or a role", async () => {
    page();
    await screen.findByText("Trader", {}, SLOW);
    const dialog = await openTool("Change model for all");
    const bulk = within(dialog).getByRole("region", {
      name: "Change model for all",
    });
    const apply = within(bulk).getByRole("button", { name: "Apply and save" });
    expect((apply as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(bulk).getByLabelText("New model"), {
      target: { value: "gpt-6-luna" },
    });
    expect((apply as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(within(bulk).getByRole("checkbox", { name: "Trader" }));
    fireEvent.click(
      within(bulk).getByRole("checkbox", { name: "Research Manager" }),
    );
    expect((apply as HTMLButtonElement).disabled).toBe(true);
  });
});
