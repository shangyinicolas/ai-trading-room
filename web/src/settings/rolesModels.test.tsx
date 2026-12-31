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
  ConfigGroupOut,
  ConfigOverviewOut,
  KindAttendanceOut,
} from "../api/types.gen";
import { RolesModels } from "./RolesModels";
import { SettingsPage } from "./SettingsPage";

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  attendance: vi.fn(),
  roles: vi.fn(),
  setPins: vi.fn(),
  saveConfig: vi.fn(),
  configHistory: vi.fn(),
  rollback: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

const SLOW = { timeout: 5000 };

const ROLES: ConfigGroupOut = {
  name: "roles",
  editable: true,
  applies: ["next_meeting"],
  configured: true,
  key_applies: {},
  locked: [],
  json_schema: {},
  values: {
    roles: [
      {
        id: "manager",
        display_name: "Manager",
        kind: "llm",
        model: "claude-sonnet-5-5",
        description: "Chairs the meeting.",
      },
      {
        id: "news_analyst",
        display_name: "News Analyst",
        kind: "llm",
        model: "claude-haiku-5-5",
        description: "Reads the news.",
      },
      {
        id: "bull_researcher",
        display_name: "Bull Researcher",
        kind: "llm",
        model: "claude-haiku-5-5",
        description: "Argues for buying.",
      },
      { id: "execution", display_name: "Execution", kind: "code" },
      {
        id: "coach",
        display_name: "Coach",
        kind: "llm",
        model: "claude-sonnet-5-5",
        description: "Reviews the week.",
      },
    ],
  },
};

const OPTIONS = {
  models: ["claude-haiku-5-5", "claude-sonnet-5-5"],
  model_providers: {},
  mcp_servers: [],
  skills: [],
  role_ids: [],
  stage_kinds: [],
};

const bench = (id: string, stage: string, group = false) => ({
  id,
  display_name: id,
  description: "",
  stage,
  group,
});

function kind(name: string, pins: string[]): KindAttendanceOut {
  return {
    kind: name,
    bench: [
      bench("news_analyst", "analysts"),
      bench("bull_researcher", "debate", true),
      bench("bear_researcher", "debate", true),
    ],
    pins,
    review: null,
    history: [],
  };
}

const ATTENDANCE: AttendanceOut = {
  core: ["manager"],
  max_analyst_invites: 3,
  deletable: [],
  kinds: [kind("premarket", []), kind("lite", [])],
};

const MEETINGS = {
  premarket: ["manager", "news_analyst", "bull_researcher", "execution"],
  lite: ["manager", "news_analyst", "bull_researcher"],
};

function panel() {
  return render(
    <RolesModels
      group={ROLES}
      options={OPTIONS}
      appliesNote="applies next meeting"
      onSaved={() => {}}
    />,
  );
}

const row = (id: string) =>
  document.querySelector(`[data-role="${id}"]`) as HTMLElement;

afterEach(cleanup);

beforeEach(() => {
  mocks.attendance.mockReset().mockResolvedValue(ATTENDANCE);
  mocks.roles.mockReset().mockResolvedValue({ roles: [], meetings: MEETINGS });
  mocks.setPins
    .mockReset()
    .mockImplementation(async (name: string, roles: string[]) =>
      kind(name, roles),
    );
  mocks.saveConfig.mockReset();
  mocks.configHistory.mockReset().mockResolvedValue([]);
  mocks.rollback.mockReset();
  mocks.config.mockReset();
});

describe("roles and models", () => {
  it("lists every role with its duty, model and attendance", async () => {
    panel();
    await waitFor(() => expect(mocks.attendance).toHaveBeenCalled());
    expect(
      await within(row("manager")).findByText("Every meeting", {}, SLOW),
    ).toBeTruthy();
    expect(
      within(row("manager")).getByText("Chairs the meeting."),
    ).toBeTruthy();
    expect(
      (
        within(row("news_analyst")).getByLabelText(
          /^Model for/,
        ) as HTMLSelectElement
      ).value,
    ).toBe("claude-haiku-5-5");
    expect(
      (
        within(row("news_analyst")).getByLabelText(
          /^Attendance of/,
        ) as HTMLSelectElement
      ).value,
    ).toBe("on_call");
    expect(within(row("execution")).getByText("Fixed code")).toBeTruthy();
    expect(within(row("execution")).getByText("Background")).toBeTruthy();
    expect(within(row("coach")).getByText("No meetings")).toBeTruthy();
  });

  it("saves a model change with the roles file", async () => {
    mocks.saveConfig.mockResolvedValue({ kind: "saved" });
    panel();
    const select = (await within(row("coach")).findByLabelText(
      /Model for/,
      {},
      SLOW,
    )) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "claude-haiku-5-5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const [group, values, confirm] = mocks.saveConfig.mock.calls[0] ?? [];
    expect(group).toBe("roles");
    expect(confirm).toBe(false);
    expect(
      (values as { roles: { id: string; model?: string }[] }).roles.find(
        (r) => r.id === "coach",
      )?.model,
    ).toBe("claude-haiku-5-5");
  });

  it("asks before a loosening model change", async () => {
    mocks.saveConfig
      .mockResolvedValueOnce({
        kind: "loosening",
        loosenings: [{ field: "coach.model", old: "a", new: "b" }],
      })
      .mockResolvedValueOnce({ kind: "saved" });
    panel();
    const select = (await within(row("coach")).findByLabelText(
      /Model for/,
      {},
      SLOW,
    )) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "claude-haiku-5-5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByRole("dialog", {}, SLOW);
    fireEvent.click(screen.getByRole("button", { name: "Yes, loosen" }));
    await waitFor(
      () => expect(mocks.saveConfig).toHaveBeenCalledTimes(2),
      SLOW,
    );
    expect(mocks.saveConfig.mock.calls[1]?.[2]).toBe(true);
  });

  it("pins a bench role in every kind where it sits on the bench", async () => {
    panel();
    const select = (await within(row("bull_researcher")).findByLabelText(
      /^Attendance of/,
      {},
      SLOW,
    )) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "always" } });
    await waitFor(() => expect(mocks.setPins).toHaveBeenCalledTimes(2), SLOW);
    expect(mocks.setPins.mock.calls).toEqual([
      ["premarket", ["bull_researcher", "bear_researcher"]],
      ["lite", ["bull_researcher", "bear_researcher"]],
    ]);
    expect(
      await within(row("bull_researcher")).findByText(
        "Attendance saved",
        {},
        SLOW,
      ),
    ).toBeTruthy();
  });
});

describe("settings page roles entry", () => {
  it("opens the roles and models group from the nav", async () => {
    const overview: ConfigOverviewOut = {
      groups: [ROLES],
      secrets: [],
      options: OPTIONS,
    };
    mocks.config.mockResolvedValue(overview);
    render(<SettingsPage />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Roles and models" }, SLOW),
    );
    expect(await screen.findByText("Reads the news.", {}, SLOW)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Role" })).toBeNull();
  });
});
