import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Person } from "./Person";

describe("Person", () => {
  it("renders a faceless figure with one head and no neck", () => {
    const { container } = render(<Person roleId="trader" />);
    const svg = container.querySelector("svg");
    expect(svg?.getAttribute("aria-hidden")).toBe("true");
    expect(svg?.getAttribute("data-zone")).toBe("trading");
    expect(svg?.querySelectorAll('[data-part="head"]').length).toBe(1);
    expect(svg?.querySelector('[data-part="neck"]')).toBeNull();
  });

  it("marks speaking and dimmed", () => {
    const { container } = render(<Person roleId="coach" speaking dimmed />);
    const svg = container.querySelector("svg");
    expect(svg?.getAttribute("data-speaking")).toBe("true");
    expect(svg?.getAttribute("data-state")).toBe("away");
  });

  it("omits the markers by default", () => {
    const { container } = render(<Person roleId="coach" />);
    const svg = container.querySelector("svg");
    expect(svg?.hasAttribute("data-speaking")).toBe(false);
    expect(svg?.hasAttribute("data-state")).toBe(false);
  });

  it("offsets the breathing phase per role", () => {
    const delay = (id: string) =>
      render(<Person roleId={id} />).container.querySelector("svg")?.style
        .animationDelay;
    expect(delay("trader")).not.toBe(delay("coach"));
  });
});
