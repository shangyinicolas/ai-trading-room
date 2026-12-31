import { X } from "lucide-react";
import { percent } from "../components/format";
import { type Key, useI18n } from "../i18n";
import type { MindLink, MindNode } from "./graph";

export const KIND: Record<MindNode["kind"], Key> = {
  core: "nodeCore",
  role: "nodeRole",
  claim: "nodeClaim",
  source: "nodeSource",
  result: "nodeResult",
};

const STANCE: Record<NonNullable<MindNode["stance"]>, Key> = {
  bullish: "stanceShortBullish",
  bearish: "stanceShortBearish",
  neutral: "stanceShortNeutral",
};

const STATE: Record<NonNullable<MindNode["state"]>, Key> = {
  ok: "sourceOk",
  stale: "sourceStale",
  missing: "sourceMissing",
};

function dot(node: MindNode): string {
  if (node.kind === "claim")
    return node.stance === "bullish"
      ? "bg-up"
      : node.stance === "bearish"
        ? "bg-down"
        : "bg-subtle";
  if (node.kind === "source")
    return node.state === "stale"
      ? "bg-warn"
      : node.state === "missing"
        ? "bg-down"
        : "bg-info";
  if (node.kind === "result") return node.error ? "bg-down" : "bg-info";
  return "bg-fg";
}

/** A list of nodes to open from the card: a dot, the text, the symbol. */
function PickList({
  nodes,
  text,
  onPick,
}: {
  nodes: MindNode[];
  text: (node: MindNode) => string;
  onPick: (id: string) => void;
}) {
  return (
    <ul className="-mx-2">
      {nodes.map((n) => (
        <li key={n.id}>
          <button
            type="button"
            onClick={() => onPick(n.id)}
            className="flex min-h-11 w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-white/5"
          >
            <span
              className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${dot(n)}`}
            />
            <span className="line-clamp-2 min-w-0 flex-1 text-xs leading-snug text-fg">
              {text(n)}
            </span>
            {n.symbol && (
              <span className="shrink-0 pt-0.5 font-mono text-[10px] text-subtle">
                {n.symbol}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** What a picked node says: the claim's text and what it cites, a source's
 * health, a tool's output, the decisions at the core. */
export function NodeCard({
  node,
  graph,
  name,
  speaking,
  onPick,
  onClose,
}: {
  node: MindNode;
  graph: { nodes: MindNode[]; links: MindLink[] };
  /** A role id as shown on the page. */
  name: (roleId: string) => string;
  speaking: boolean;
  onPick: (id: string) => void;
  onClose: () => void;
}) {
  const { t, word } = useI18n();
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const title =
    node.kind === "core"
      ? t("nodeCore")
      : node.kind === "role" || node.kind === "claim"
        ? name(node.roleId ?? "")
        : (node.text ?? "");
  const cites = graph.links
    .filter((l) => l.kind === "cites" && l.source === node.id)
    .map((l) => byId.get(l.target))
    .filter((n): n is MindNode => n !== undefined);
  const citedBy = graph.links.filter(
    (l) => l.kind === "cites" && l.target === node.id,
  ).length;
  // Newest first: in a live meeting the latest is what is being said.
  const claims =
    node.kind === "role"
      ? graph.nodes
          .filter((n) => n.kind === "claim" && n.roleId === node.roleId)
          .reverse()
      : [];
  const calls =
    node.kind === "source"
      ? graph.links
          .filter((l) => l.kind === "from" && l.target === node.id)
          .map((l) => byId.get(l.source))
          .filter((n): n is MindNode => n !== undefined)
          .reverse()
      : [];
  // Claims citing the source itself or one of its calls.
  const citing = (() => {
    if (node.kind !== "source") return [];
    const ids = new Set([node.id, ...calls.map((c) => c.id)]);
    const out = new Set<string>();
    for (const l of graph.links)
      if (l.kind === "cites" && ids.has(l.target)) out.add(l.source);
    return graph.nodes.filter((n) => out.has(n.id)).reverse();
  })();

  return (
    <section
      aria-label={`${t(KIND[node.kind])}: ${title}`}
      className={`radar-card ${node.kind === "source" ? "is-target" : ""} flex max-h-full min-h-0 flex-col overflow-hidden`}
    >
      <header className="flex items-start gap-3 border-b border-white/10 px-4 py-3">
        <span
          className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${dot(node)}`}
        />
        <div className="min-w-0 flex-1">
          <p className="font-mono text-[10.5px] font-semibold tracking-[0.22em] text-[var(--r-amber)] uppercase">
            {t(KIND[node.kind])}
            {node.kind === "claim" && node.stance && (
              <> · {t(STANCE[node.stance])}</>
            )}
          </p>
          <h2 className="truncate text-sm font-semibold text-fg">{title}</h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("closeDialog")}
          title={t("closeDialog")}
          className="-m-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-white/10 hover:text-fg"
        >
          <X size={16} />
        </button>
      </header>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3 text-sm leading-relaxed text-muted">
        {node.kind === "core" &&
          (node.decisions && node.decisions.length > 0 ? (
            <ul className="space-y-3">
              {node.decisions.map((d) => (
                <li key={d.symbol}>
                  <p className="flex flex-wrap items-baseline gap-x-2 text-fg">
                    <span className="font-mono font-semibold">{d.symbol}</span>
                    <span>{word(d.rating)}</span>
                    {d.weight && (
                      <span className="num text-xs text-muted">
                        {t("decisionWeight", { pct: percent(d.weight) })}
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-subtle">
                    {t("decisionBy", { name: name(d.by) })}
                  </p>
                  {d.rationale && <p className="mt-1">{d.rationale}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p>{t("noDecisionYet")}</p>
          ))}
        {node.kind === "role" && (
          <>
            <p className="flex flex-wrap items-center gap-2">
              <span>{t("nodeClaims", { n: claims.length })}</span>
              {speaking && (
                <span className="rounded-sm bg-[var(--r-cy)]/15 px-2 py-0.5 text-xs font-medium text-[var(--r-cy)]">
                  {t("speakingNow")}
                </span>
              )}
            </p>
            <PickList
              nodes={claims}
              text={(n) => n.text ?? ""}
              onPick={onPick}
            />
          </>
        )}
        {node.kind === "claim" && (
          <>
            <p className="text-fg">{node.text}</p>
            {cites.length > 0 && (
              <div>
                <p className="mb-1.5 text-xs text-subtle">{t("nodeCites")}</p>
                <div className="flex flex-wrap gap-1.5">
                  {cites.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => onPick(c.id)}
                      className="flex min-h-11 items-center gap-1.5 rounded-full border border-white/15 px-3 font-mono text-xs text-fg transition-colors hover:border-[var(--r-cy)]"
                    >
                      <span className={`h-1.5 w-1.5 rounded-full ${dot(c)}`} />
                      {c.text}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
        {node.kind === "source" && (
          <>
            <p className="text-fg">
              {node.state ? t(STATE[node.state]) : t("sourceUnknown")}
            </p>
            {node.detail && <p>{node.detail}</p>}
            <p className="text-xs text-subtle">
              {t("nodeResults", { n: calls.length })}
            </p>
            <PickList
              nodes={calls}
              text={(n) => `${n.text ?? ""} · ${name(n.roleId ?? "")}`}
              onPick={onPick}
            />
            {citing.length > 0 && (
              <>
                <p className="text-xs text-subtle">
                  {t("nodeCitedBy", { n: citing.length })}
                </p>
                <PickList
                  nodes={citing}
                  text={(n) => n.text ?? ""}
                  onPick={onPick}
                />
              </>
            )}
          </>
        )}
        {node.kind === "result" && (
          <>
            <p className="text-xs text-subtle">
              {name(node.roleId ?? "")}
              {citedBy > 0 && <> · {t("nodeCitedBy", { n: citedBy })}</>}
            </p>
            {node.error && <p className="text-down">{t("resultError")}</p>}
            {node.detail && (
              <pre className="max-h-72 overflow-auto rounded-lg bg-black/30 p-3 font-mono text-[11px] leading-snug whitespace-pre-wrap text-muted">
                {node.detail}
              </pre>
            )}
          </>
        )}
      </div>
    </section>
  );
}
