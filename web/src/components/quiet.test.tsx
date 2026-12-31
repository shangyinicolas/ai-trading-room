import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { QuietBanner } from "./QuietBanner";

afterEach(cleanup);

function show(status: string | null) {
  render(
    <QuietBanner
      today={{
        premarket:
          status === null
            ? null
            : { status, reason: "Nothing moved.", meeting_id: null },
      }}
    />,
  );
}

describe("QuietBanner", () => {
  it("explains a quiet morning", () => {
    show("quiet");
    expect(screen.getByText(/Nothing moved\./)).toBeTruthy();
  });

  it("stays hidden when the meeting ran", () => {
    show("started");
    expect(screen.queryByText(/Nothing moved\./)).toBeNull();
  });

  it("stays hidden with no job today", () => {
    show(null);
    expect(screen.queryByText(/Nothing moved\./)).toBeNull();
  });
});
