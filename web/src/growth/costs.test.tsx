import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CostsOut } from "../api/types.gen";
import { CostBreakdown, tokens, usd } from "./CostBreakdown";

vi.mock("../api/client", () => ({ api: {} }));

const SLOW = { timeout: 10000 };

const DATA: CostsOut = {
  window: "week",
  since: "2026-12-16T05:00:00Z",
  total_usd: "0.46",
  total_aud: "0.92",
  meetings: 2,
  models: [
    {
      model: "claude-sonnet-5-5",
      provider: "anthropic",
      calls: 2,
      meetings: 1,
      input_tokens: 1_200_000,
      output_tokens: 34_000,
      cache_read_tokens: 0,
      cost_usd: "0.40",
      cost_aud: "0.80",
      per_meeting_usd: "0.4000",
    },
    {
      model: "deepseek-v4-pro",
      provider: "deepseek",
      calls: 1,
      meetings: 1,
      input_tokens: 900,
      output_tokens: 80,
      cache_read_tokens: 0,
      cost_usd: "0.06",
      cost_aud: "0.12",
      per_meeting_usd: "0.0600",
    },
  ],
  roles: [
    {
      role_id: "trader",
      display_name: "Trader",
      current_model: "deepseek-v4-pro",
      cost_usd: "0.46",
      models: [
        {
          model: "claude-sonnet-5-5",
          provider: "anthropic",
          calls: 2,
          meetings: 1,
          cost_usd: "0.40",
          per_meeting_usd: "0.4000",
        },
        {
          model: "deepseek-v4-pro",
          provider: "deepseek",
          calls: 1,
          meetings: 1,
          cost_usd: "0.06",
          per_meeting_usd: "0.0600",
        },
      ],
    },
  ],
  daily_budget_usd: "5",
  monthly_budget_usd: "60",
  today_usd: "0.06",
  month_usd: "0.46",
};

afterEach(cleanup);

function show(load: (w: CostsOut["window"]) => Promise<CostsOut>) {
  return render(<CostBreakdown load={load} />);
}

describe("cost breakdown", () => {
  it("formats small amounts and tokens", () => {
    expect(usd("0")).toBe("$0");
    expect(usd("12.345")).toBe("$12.35");
    expect(usd("0.0456")).toBe("$0.046");
    expect(usd("0.00123")).toBe("$0.0012");
    expect(tokens(1_200_000)).toBe("1.2M");
    expect(tokens(34_000)).toBe("34k");
    expect(tokens(80)).toBe("80");
  });

  it(
    "lists models and each role's cost per meeting per model",
    SLOW,
    async () => {
      const load = vi.fn().mockResolvedValue(DATA);
      show(load);
      expect(load).toHaveBeenCalledWith("week");
      const section = await screen.findByRole("region", {
        name: "Spending by model",
      });
      await within(section).findByText("87%");
      expect(
        within(section).getByText("1.2M in · 34k out tokens"),
      ).toBeTruthy();
      const chips = within(section).getAllByText(/per meeting/);
      expect(chips.map((c) => c.textContent)).toContain("$0.060 per meeting");
      expect(within(section).getByTitle("Its model now").textContent).toContain(
        "deepseek-v4-pro",
      );
    },
  );

  it("reloads when the window changes", SLOW, async () => {
    const load = vi
      .fn()
      .mockResolvedValueOnce(DATA)
      .mockResolvedValueOnce({
        ...DATA,
        window: "all",
        models: [],
        roles: [],
      });
    show(load);
    await screen.findByText("87%");
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    expect(load).toHaveBeenLastCalledWith("all");
    expect(await screen.findByText("No LLM calls in this window")).toBeTruthy();
  });
});
