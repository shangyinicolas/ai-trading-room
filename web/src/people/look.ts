export type Zone =
  | "analysis"
  | "research"
  | "trading"
  | "risk"
  | "management"
  | "support";

export type Look = {
  skin: string;
  hair: string;
  style: "short" | "long" | "bun";
  tie: boolean;
};

export function zoneOf(roleId: string): Zone {
  if (roleId.endsWith("_analyst")) return "analysis";
  if (
    roleId.startsWith("bull_") ||
    roleId.startsWith("bear_") ||
    roleId === "research_manager"
  )
    return "research";
  if (roleId === "trader") return "trading";
  if (roleId.endsWith("_risk")) return "risk";
  if (roleId === "portfolio_manager" || roleId === "manager")
    return "management";
  return "support";
}

const SKINS: string[] = ["#f1c9a5", "#e8b48a", "#d19a72", "#b97d55", "#8d5a3b"];
const HAIRS: string[] = [
  "#2b1d14",
  "#4a3020",
  "#1a1a1f",
  "#7a4a25",
  "#9a9aa3",
  "#b5651d",
];
const STYLES: Look["style"][] = ["short", "long", "bun"];

// FNV-1a, then a murmur-style finaliser so nearby ids spread out.
function hash(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  h ^= h >>> 16;
  h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13;
  h = Math.imul(h, 0xc2b2ae35);
  h ^= h >>> 16;
  return h >>> 0;
}

function pick<T>(items: T[], n: number): T {
  return items[n % items.length] as T;
}

export function lookOf(roleId: string): Look {
  const h = hash(roleId);
  const zone = zoneOf(roleId);
  return {
    skin: pick(SKINS, h),
    hair: pick(HAIRS, Math.floor(h / 5)),
    style: pick(STYLES, Math.floor(h / 30)),
    tie:
      zone === "management" ||
      roleId === "research_manager" ||
      roleId === "trader",
  };
}

/** A negative delay in seconds, so figures breathe out of phase. */
export function breatheDelay(roleId: string): number {
  return -((hash(`breathe:${roleId}`) % 40) / 10);
}
