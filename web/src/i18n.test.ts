import { describe, expect, it } from "vitest";
import { i18n } from "./i18n";

describe("i18n", () => {
  it("fills named values into a string", () => {
    expect(i18n.t("changes", { count: 3 })).toBe("Changes (3)");
  });

  it("uses the given name, and turns a bare id into words", () => {
    expect(i18n.word("bull_researcher", "Bull Researcher")).toBe(
      "Bull Researcher",
    );
    expect(i18n.word("risk_debate")).toBe("risk debate");
  });
});
