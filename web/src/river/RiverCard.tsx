import { X } from "lucide-react";
import type { Event } from "../api/types.gen";
import { type Key, useI18n } from "../i18n";
import { sectorOf } from "../mind/radarModel";
import { SECTOR_KEY } from "../mind/SidePanel";
import { TONE_COLOUR } from "./River";
import type { RiverLink, RiverModel, RiverNode, Stance } from "./riverModel";

const STANCE_WORD: Record<Stance, Key> = {
  bullish: "stanceShortBullish",
  bearish: "stanceShortBearish",
  neutral: "stanceShortNeutral",
};

interface Said {
  key: string;
  text: string;
  tone: Stance;
  at: string;
}

/** What a role said on the symbol: its claims, or its speeches when it
 * made none. */
export function saidBy(events: Event[], roleId: string): Said[] {
  const claims: Said[] = [];
  const speeches: Said[] = [];
  for (const e of events) {
    if (e.sender !== roleId) continue;
    if (e.type === "speech") {
      const raw = e.content.claims;
      if (Array.isArray(raw))
        raw.forEach((c, i) => {
          const claim = c as { text?: unknown; stance?: unknown };
          if (typeof claim.text !== "string") return;
          const tone =
            claim.stance === "bullish" || claim.stance === "bearish"
              ? claim.stance
              : "neutral";
          claims.push({
            key: `${e.seq}-${i}`,
            text: claim.text,
            tone,
            at: e.at,
          });
        });
      const text = typeof e.content.text === "string" ? e.content.text : "";
      if (text)
        speeches.push({
          key: `${e.seq}`,
          text: text
            .replace(/[*#>`]/g, "")
            .replace(/\s+/g, " ")
            .trim(),
          tone: "neutral",
          at: e.at,
        });
    } else if (e.type === "decision" && typeof e.content.rationale === "string")
      speeches.push({
        key: `${e.seq}`,
        text: e.content.rationale,
        tone: "neutral",
        at: e.at,
      });
  }
  return claims.length > 0 ? claims : speeches;
}

/** The side card of a picked bar: where its flow comes from and goes, and
 * what it said. */
export function RiverCard({
  node,
  model,
  events,
  name,
  rating,
  timeOf,
  onPick,
  onClose,
}: {
  node: RiverNode;
  model: RiverModel;
  events: Event[];
  /** A node's display name by node id. */
  name: (id: string) => string;
  /** A role's latest rating, in words. */
  rating: (roleId: string) => string;
  timeOf: (iso: string) => string;
  onPick: (id: string) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const title = name(node.id);
  const ins = model.links.filter((l) => l.target === node.id);
  const outs = model.links.filter((l) => l.source === node.id);
  const claimed =
    node.claims.bullish + node.claims.bearish + node.claims.neutral;
  const said = node.roleId ? saidBy(events, node.roleId) : [];
  const kind =
    node.kind === "source"
      ? t("nodeSource")
      : node.roleId
        ? t(SECTOR_KEY[sectorOf(node.roleId)])
        : "";
  const meta =
    node.kind === "source"
      ? t("riverSourceMeta", { calls: node.calls })
      : claimed > 0
        ? t("riverRoleMeta", { calls: node.calls, claims: claimed })
        : t("riverRoleSpeechMeta", {
            calls: node.calls,
            speeches: node.speeches,
          });

  const amount = (l: RiverLink, from: RiverNode | undefined) => {
    switch (l.basis) {
      case "calls":
        return t("riverCalls", { n: l.value });
      case "stance":
        return `${l.value} ${t(STANCE_WORD[l.tone as Stance])}`;
      case "speech":
        return t("riverSpeechCount", { n: l.value });
      case "decision":
        return from?.roleId ? rating(from.roleId) : "";
    }
  };
  const byId = new Map(model.nodes.map((n) => [n.id, n]));

  const rows = (links: RiverLink[], dir: "in" | "out") =>
    links.map((l) => {
      const other = dir === "in" ? l.source : l.target;
      return (
        <li key={l.id}>
          <button
            type="button"
            onClick={() => other !== "decision" && onPick(other)}
            className="grid min-h-10 w-full grid-cols-[1fr_auto] items-center gap-3 border-b border-[#222029] py-1.5 text-left text-[13px] text-[var(--v-ink2)] hover:text-[var(--v-ink)]"
          >
            <span className="truncate">
              {dir === "out" ? "→ " : ""}
              {name(other)}
            </span>
            <b
              className="font-mono text-[13px] font-semibold"
              style={{ color: TONE_COLOUR[l.tone] }}
            >
              {amount(l, byId.get(l.source))}
            </b>
          </button>
        </li>
      );
    });

  return (
    <div data-testid="river-card" className="flex min-h-0 flex-col">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="font-mono text-[11px] font-semibold tracking-[0.2em] text-[var(--v-data)]">
            {kind}
          </p>
          <h2 className="mt-1 text-[22px] font-bold text-[var(--v-ink)]">
            {title}
          </h2>
          <p className="mt-0.5 text-xs text-[var(--v-ink3)]">{meta}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("close", { title })}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-[var(--v-ink3)] hover:bg-white/5 hover:text-[var(--v-ink)]"
        >
          <X size={16} />
        </button>
      </div>
      {ins.length > 0 && (
        <>
          <h3 className="mt-5 mb-1 font-mono text-[11px] font-semibold tracking-[0.18em] text-[var(--v-ink3)]">
            {t("riverInflow")}
          </h3>
          <ul>{rows(ins, "in")}</ul>
        </>
      )}
      {outs.length > 0 && (
        <>
          <h3 className="mt-5 mb-1 font-mono text-[11px] font-semibold tracking-[0.18em] text-[var(--v-ink3)]">
            {t("riverOutflow")}
          </h3>
          <ul>{rows(outs, "out")}</ul>
        </>
      )}
      {said.length > 0 && (
        <>
          <h3 className="mt-5 mb-1 font-mono text-[11px] font-semibold tracking-[0.18em] text-[var(--v-ink3)]">
            {claimed > 0 ? t("radarClaims") : t("riverSpeeches")}
          </h3>
          <ul>
            {said.map((s) => (
              <li
                key={s.key}
                className="flex gap-2.5 border-b border-[#222029] py-2.5 text-[13px] leading-relaxed text-[var(--v-ink)]"
              >
                <i
                  className="w-[3px] shrink-0 rounded-sm"
                  style={{ background: TONE_COLOUR[s.tone] }}
                />
                <div className="min-w-0">
                  <p className={claimed > 0 ? "" : "line-clamp-4"}>{s.text}</p>
                  <time className="block font-mono text-[11px] text-[var(--v-ink3)]">
                    {timeOf(s.at)}
                  </time>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
