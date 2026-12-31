import type { ReactNode } from "react";
import { DemoApp } from "./DemoApp";
import recording from "./recording.json";
import { installDemo, type Recording } from "./server";

/** Puts the recording in place of the backend, then hands back the page. */
export function startDemo(): ReactNode {
  installDemo(recording as unknown as Recording);
  return <DemoApp />;
}
