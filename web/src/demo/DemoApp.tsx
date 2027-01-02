import { App } from "../App";

const REPO = "https://github.com/shangyinicolas/ai-trading-room";

/** The app under a strip that says what this is and where to get it. */
export function DemoApp() {
  return (
    <div className="flex h-dvh flex-col">
      <aside
        aria-label="About this demo"
        className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 bg-slate-900 px-4 py-2 text-xs text-slate-300 sm:text-sm"
      >
        <span className="min-w-0 flex-1">
          <b className="text-white">Recorded demo.</b> Scripted roles, a fake
          broker and made-up holdings
          <span className="hidden sm:inline">
            : no model was called and nothing was traded. Not investment advice
          </span>
          .
        </span>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="rounded-full border border-slate-600 px-3 py-1 hover:bg-slate-800"
        >
          Play again
        </button>
        <a
          href={REPO}
          className="rounded-full bg-sky-300 px-3 py-1 font-semibold text-slate-950 hover:bg-sky-200"
        >
          Get it on GitHub
        </a>
      </aside>
      <div className="min-h-0 flex-1">
        <App />
      </div>
    </div>
  );
}
