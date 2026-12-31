import type { I18n, Key } from "../i18n";

/** Stage ids the server sends in STATUS events (meeting/config.py StageKind,
 * plus the list review's extra rounds). */
const STAGE_KEYS: Record<string, Key> = {
  manager_open: "stepManagerOpen",
  core_etf: "stepCoreEtf",
  list_review: "stepListReview",
  list_round: "stepListRound",
  analysts: "stepAnalysts",
  debate: "stepDebate",
  research_manager: "stepResearchManager",
  trader: "stepTrader",
  risk_debate: "stepRiskDebate",
  portfolio_manager: "stepPortfolioManager",
  manager_report: "stepManagerReport",
  countdown: "stepCountdown",
  execution: "stepExecution",
  manager_followup: "stepManagerFollowup",
  manager_close: "stepManagerClose",
};

/** A stage's name in the page language; an unknown id falls back to the
 * server-word lookup (underscores become spaces in English). */
export function stageName(id: string, i18n: Pick<I18n, "t" | "word">): string {
  const key = STAGE_KEYS[id];
  return key ? i18n.t(key) : i18n.word(id);
}
