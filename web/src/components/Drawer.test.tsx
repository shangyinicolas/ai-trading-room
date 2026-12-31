import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { isLoggedOut, UnauthorizedError } from "../api/client";
import { Drawer } from "./Drawer";

afterEach(cleanup);

describe("Drawer", () => {
  it("open drawer has a backdrop and a close button that both close it", () => {
    const onClose = vi.fn();
    render(
      <Drawer open side="left" title="Meetings" onClose={onClose}>
        <p>list</p>
      </Drawer>,
    );
    fireEvent.click(screen.getByLabelText("Close Meetings"));
    fireEvent.click(screen.getByTestId("drawer-backdrop"));
    expect(onClose).toHaveBeenCalledTimes(2);
    expect(screen.getByText("list")).toBeTruthy();
  });

  it("Escape closes an open drawer", () => {
    const onClose = vi.fn();
    render(
      <Drawer open side="right" title="Roles" onClose={onClose}>
        <p>roles</p>
      </Drawer>,
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("closed drawer shows no backdrop", () => {
    render(
      <Drawer open={false} side="left" title="Meetings" onClose={() => {}}>
        <p>list</p>
      </Drawer>,
    );
    expect(screen.queryByTestId("drawer-backdrop")).toBeNull();
  });
});

describe("isLoggedOut", () => {
  it("only a 401 logs the user out", () => {
    expect(isLoggedOut(new UnauthorizedError("401"))).toBe(true);
    expect(isLoggedOut(new TypeError("Failed to fetch"))).toBe(false);
    expect(isLoggedOut(new Error("/api/summary failed: 500"))).toBe(false);
  });
});
