import { type ReactNode, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./index.css";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("missing #root element");
}
const show = (page: ReactNode) =>
  createRoot(root).render(<StrictMode>{page}</StrictMode>);

// `npm run build:demo` makes the online demo; a normal build drops this branch.
if (import.meta.env.MODE === "demo") {
  void import("./demo/start").then(({ startDemo }) => show(startDemo()));
} else {
  show(<App />);
}
