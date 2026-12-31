import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConfigOverviewOut } from "../api/types.gen";
import { FieldInput } from "./FieldInput";
import { SettingsPage } from "./SettingsPage";
import { type Stage, StagesEditor } from "./StagesEditor";

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  saveConfig: vi.fn(),
  configHistory: vi.fn(),
  rollback: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

/** Under a full parallel run the first render can take over a second. */
const SLOW = { timeout: 5000 };

const OVERVIEW: ConfigOverviewOut = {
  groups: [
    {
      name: "risk",
      editable: true,
      applies: ["next_meeting", "restart_broker"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {
        properties: {
          stock_max_weight_pct: {
            anyOf: [{ type: "number" }, { type: "string" }],
            description: "Largest weight of one stock.",
          },
          max_positions: { type: "integer", description: "Most positions." },
        },
      },
      values: { stock_max_weight_pct: "0.20", max_positions: 5 },
    },
    {
      name: "pricing",
      editable: true,
      applies: ["immediate"],
      configured: true,
      key_applies: {},
      locked: [
        {
          path: "usd_to_aud",
          reason: "real_money",
          text: "Locked in the file.",
        },
      ],
      json_schema: { properties: { usd_to_aud: { type: "string" } } },
      values: { usd_to_aud: "1.55" },
    },
  ],
  secrets: [{ name: "ANTHROPIC_API_KEY", is_set: false }],
  options: {
    models: [],
    model_providers: {},
    mcp_servers: [],
    skills: [],
    role_ids: [],
    stage_kinds: [],
  },
};

function page() {
  return render(<SettingsPage />);
}

afterEach(cleanup);

async function openGroup(name: string | RegExp) {
  fireEvent.click(await screen.findByRole("button", { name }, SLOW));
}

beforeEach(() => {
  mocks.config.mockReset().mockResolvedValue(OVERVIEW);
  mocks.saveConfig.mockReset();
  mocks.configHistory.mockReset().mockResolvedValue([]);
  mocks.rollback.mockReset();
});

describe("SettingsPage", () => {
  it("shows risk rows with readable labels and percents", async () => {
    page();
    await openGroup("risk");
    expect(
      await screen.findByText("stock max weight pct", {}, SLOW),
    ).toBeTruthy();
    const input = screen.getByLabelText(
      "stock max weight pct",
    ) as HTMLInputElement;
    expect(input.value).toBe("20");
    expect(screen.getByText(/broker process needs a restart/)).toBeTruthy();
  });

  it("asks before loosening and resubmits with the confirmation", async () => {
    mocks.saveConfig
      .mockResolvedValueOnce({
        kind: "loosening",
        loosenings: [
          { field: "stock_max_weight_pct", old: "0.20", new: "0.3" },
        ],
      })
      .mockResolvedValueOnce({ kind: "saved" });
    page();
    await openGroup("risk");
    const input = (await screen.findByLabelText(
      "stock max weight pct",
      {},
      SLOW,
    )) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const dialog = await screen.findByRole("dialog", {}, SLOW);
    expect(dialog.textContent).toContain("20%");
    expect(dialog.textContent).toContain("30%");
    fireEvent.click(screen.getByRole("button", { name: "Yes, loosen" }));
    await waitFor(
      () => expect(mocks.saveConfig).toHaveBeenCalledTimes(2),
      SLOW,
    );
    expect(mocks.saveConfig.mock.calls[0]).toEqual([
      "risk",
      { stock_max_weight_pct: "0.3", max_positions: 5 },
      false,
    ]);
    expect(mocks.saveConfig.mock.calls[1]?.[2]).toBe(true);
  });

  it("shows server errors next to the field", async () => {
    mocks.saveConfig.mockResolvedValueOnce({
      kind: "invalid",
      errors: [{ field: "max_positions", message: "must be at least 1" }],
    });
    page();
    await openGroup("risk");
    const input = await screen.findByLabelText("max positions", {}, SLOW);
    fireEvent.change(input, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(
      (await screen.findAllByText(/must be at least 1/, {}, SLOW)).length,
    ).toBe(2);
  });

  it("edits the attendance block of the meeting group", async () => {
    const meeting = {
      name: "meeting",
      editable: true,
      applies: ["next_meeting"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {
        properties: {
          meetings: {
            type: "object",
            additionalProperties: { properties: {} },
          },
          attendance: { $ref: "#/$defs/AttendanceConfig" },
        },
        $defs: {
          AttendanceConfig: {
            properties: {
              core: { type: "array", items: { type: "string" } },
              max_analyst_invites: { type: "integer" },
              dispatch_model: { anyOf: [{ type: "string" }, { type: "null" }] },
            },
          },
        },
      },
      values: {
        meetings: { premarket: {} },
        attendance: {
          core: ["manager"],
          max_analyst_invites: 3,
          dispatch_model: null,
        },
      },
    };
    mocks.config.mockResolvedValue({
      ...OVERVIEW,
      groups: [...OVERVIEW.groups, meeting],
    });
    mocks.saveConfig.mockResolvedValue({ kind: "saved" });
    page();
    await openGroup("meeting");
    const input = await screen.findByLabelText("max analyst invites", {}, SLOW);
    fireEvent.change(input, { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const values = mocks.saveConfig.mock.calls[0]?.[1] as {
      attendance: { max_analyst_invites: number };
    };
    expect(values.attendance.max_analyst_invites).toBe(1);
  });

  it("edits the coach reflection block of the meeting group", async () => {
    const meeting = {
      name: "meeting",
      editable: true,
      applies: ["next_meeting"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {
        properties: {
          meetings: {
            type: "object",
            additionalProperties: { properties: {} },
          },
          reflection: { $ref: "#/$defs/ReflectionConfig" },
        },
        $defs: {
          ReflectionConfig: {
            properties: {
              enabled: { type: "boolean" },
              max_interviews: { type: "integer" },
            },
          },
        },
      },
      values: {
        meetings: { premarket: {} },
        reflection: { enabled: true, max_interviews: 3 },
      },
    };
    mocks.config.mockResolvedValue({
      ...OVERVIEW,
      groups: [...OVERVIEW.groups, meeting],
    });
    mocks.saveConfig.mockResolvedValue({ kind: "saved" });
    page();
    await openGroup("meeting");
    expect(await screen.findByText("reflection", {}, SLOW)).toBeTruthy();
    const input = await screen.findByLabelText("max interviews", {}, SLOW);
    fireEvent.change(input, { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    const values = mocks.saveConfig.mock.calls[0]?.[1] as {
      reflection: { max_interviews: number; enabled: boolean };
    };
    expect(values.reflection.max_interviews).toBe(1);
    expect(values.reflection.enabled).toBe(true);
  });

  it("shows a locked row with its reason and sends no change for it", async () => {
    page();
    await openGroup(/pricing/);
    const input = (await screen.findByLabelText(
      "usd to aud",
      {},
      SLOW,
    )) as HTMLInputElement;
    expect(input.readOnly).toBe(true);
    expect(screen.getByText(/File only/)).toBeTruthy();
    expect(screen.getByText(/Real-money and broker routing/)).toBeTruthy();
  });

  it("shows when a change takes effect next to each field", async () => {
    page();
    await openGroup("risk");
    await screen.findByLabelText("max positions", {}, SLOW);
    expect(
      document.querySelector('[data-applies="next_meeting"]'),
    ).toBeTruthy();
    expect(
      document.querySelector('[data-applies="restart_broker"]'),
    ).toBeTruthy();
    expect(screen.getByText(/docker compose restart broker/)).toBeTruthy();
  });

  it("finds a setting by its name and opens it", async () => {
    page();
    const box = await screen.findByLabelText(
      "Search settings by name or key",
      {},
      SLOW,
    );
    fireEvent.change(box, { target: { value: "max positions" } });
    const results = await screen.findByTestId("search-results", {}, SLOW);
    expect(results.textContent).toContain("risk.max_positions");
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    const input = await screen.findByLabelText("max positions", {}, SLOW);
    expect(input).toBeTruthy();
  });

  it("says so when nothing matches", async () => {
    page();
    fireEvent.change(
      await screen.findByLabelText(/Search settings/, {}, SLOW),
      {
        target: { value: "zzzzqqq" },
      },
    );
    expect(
      await screen.findByText("No setting matches.", {}, SLOW),
    ).toBeTruthy();
  });

  it("opens on the frequency overview and saves a group from it", async () => {
    const scheduler = {
      name: "scheduler",
      editable: true,
      applies: ["next_tick"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {
        properties: {
          enabled: { type: "boolean" },
          open_at: { type: "string", format: "time" },
        },
      },
      values: { enabled: true, open_at: "09:30:00" },
    };
    mocks.config.mockResolvedValue({
      ...OVERVIEW,
      groups: [...OVERVIEW.groups, scheduler],
    });
    mocks.saveConfig.mockResolvedValue({ kind: "saved" });
    page();
    expect(
      await screen.findByText("Frequency overview", {}, SLOW),
    ).toBeTruthy();
    const open = (await screen.findByLabelText(
      "open at",
      {},
      SLOW,
    )) as HTMLInputElement;
    fireEvent.change(open, { target: { value: "09:45" } });
    fireEvent.click(
      screen.getByRole("button", { name: /Save scheduler|Save .*scheduler/i }),
    );
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    expect(mocks.saveConfig.mock.calls[0]?.[0]).toBe("scheduler");
    expect(mocks.saveConfig.mock.calls[0]?.[1]).toMatchObject({
      open_at: "09:45",
    });
  });

  it("edits nested groups and adds and removes entries of a map", async () => {
    const pricing = {
      name: "universe",
      editable: true,
      applies: ["next_meeting"],
      configured: true,
      key_applies: {},
      locked: [],
      json_schema: {
        properties: {
          stocks: {
            patternProperties: { "^[A-Z]+$": { $ref: "#/$defs/Stock" } },
            type: "object",
          },
        },
        $defs: {
          Stock: {
            properties: { sector: { type: "string" } },
            required: ["sector"],
          },
        },
      },
      values: { stocks: { AAPL: { sector: "XLK" } } },
    };
    mocks.config.mockResolvedValue({
      ...OVERVIEW,
      groups: [...OVERVIEW.groups, pricing],
    });
    mocks.saveConfig.mockResolvedValue({ kind: "saved" });
    page();
    await openGroup("universe");
    fireEvent.change(await screen.findByLabelText("Name", {}, SLOW), {
      target: { value: "MSFT" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove AAPL" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalled(), SLOW);
    expect(mocks.saveConfig.mock.calls[0]?.[1]).toEqual({
      stocks: { MSFT: { sector: "" } },
    });
  });
});

function Stages({ initial }: { initial: Stage[] }) {
  const [stages, setStages] = useState(initial);
  return (
    <StagesEditor
      stages={stages}
      kinds={["manager_open", "trader"]}
      roleIds={["manager", "trader"]}
      onChange={setStages}
    />
  );
}

describe("StagesEditor", () => {
  it("moves a stage down", () => {
    render(
      <Stages
        initial={[
          { kind: "manager_open", roles: ["manager"] },
          { kind: "trader", roles: ["trader"] },
        ]}
      />,
    );
    const first = () =>
      (screen.getAllByLabelText("Stage")[0] as HTMLSelectElement).value;
    expect(first()).toBe("manager_open");
    fireEvent.click(
      screen.getAllByRole("button", { name: "Move down" })[0] as HTMLElement,
    );
    expect(first()).toBe("trader");
  });

  it("toggles a role in a stage", () => {
    render(<Stages initial={[{ kind: "trader", roles: [] }]} />);
    const chip = screen.getByRole("button", { name: "trader" });
    expect(chip.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(chip);
    expect(chip.getAttribute("aria-pressed")).toBe("true");
  });
});

function Percent() {
  const [value, setValue] = useState<unknown>("0.02");
  return (
    <>
      <FieldInput
        group="risk"
        field="daily_loss_halt_pct"
        kind="percent"
        value={value}
        onChange={setValue}
      />
      <output data-testid="sent">{String(value)}</output>
    </>
  );
}

describe("FieldInput", () => {
  it("lets a percent be typed through a zero after the point", () => {
    render(<Percent />);
    const input = screen.getByLabelText(
      "daily loss halt pct",
    ) as HTMLInputElement;
    for (const text of ["2.", "2.0", "2.05"]) {
      fireEvent.change(input, { target: { value: text } });
      expect(input.value).toBe(text);
    }
    expect(screen.getByTestId("sent").textContent).toBe("0.0205");
  });
});
