import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

afterEach(cleanup);

describe("Markdown", () => {
  it("renders bold, code, paragraphs, line breaks and lists", () => {
    const { container } = render(
      <Markdown
        text={
          "**Meeting started** (08:30)\nsecond line\n\n**Account**: equity `$96.40`\n- META raised\n- GOOGL postponed\n1. one\n2. two"
        }
      />,
    );
    expect(container.textContent).not.toContain("**");
    expect(container.textContent).not.toContain("`");
    const strong = [...container.querySelectorAll("strong")].map(
      (s) => s.textContent,
    );
    expect(strong).toEqual(["Meeting started", "Account"]);
    expect(container.querySelector("code")?.textContent).toBe("$96.40");
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect(container.querySelectorAll("br")).toHaveLength(1);
    expect(container.querySelectorAll("ul li")).toHaveLength(2);
    expect(container.querySelectorAll("ol li")).toHaveLength(2);
  });

  it("never turns text into HTML", () => {
    const { container } = render(
      <Markdown text={'<img src=x onerror="alert(1)"> **<b>hi</b>**'} />,
    );
    expect(container.querySelector("img")).toBe(null);
    expect(container.querySelector("b")).toBe(null);
    expect(container.textContent).toContain("<img src=x");
    expect(container.querySelector("strong")?.textContent).toBe("<b>hi</b>");
  });

  it("leaves a lone asterisk alone", () => {
    const { container } = render(<Markdown text="2 * 3 = 6" />);
    expect(container.textContent).toBe("2 * 3 = 6");
  });
});
