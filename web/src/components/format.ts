/** Display helpers only; the page never calculates with money. */

export function percent(fraction: unknown): string {
  const value = Number(fraction);
  return Number.isFinite(value)
    ? `${(value * 100).toFixed(1)}%`
    : String(fraction);
}

/** A moment in the viewer's time zone, written in the page language's style. */
export function localTime(iso: string, locale = "en-AU"): string {
  return new Date(iso).toLocaleString(locale, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/** A recorded money string with thousands separators; no arithmetic. */
export function money(value: string | null | undefined): string {
  if (value === null || value === undefined) return "?";
  const [whole = "", fraction] = value.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return fraction === undefined ? grouped : `${grouped}.${fraction}`;
}

/** A profit or loss string with its sign in front of the dollar. */
export function signedMoney(value: string): string {
  if (value.startsWith("-")) return `-$${money(value.slice(1))}`;
  return Number(value) === 0 ? `$${money(value)}` : `+$${money(value)}`;
}

/** A gain or loss fraction as a percentage with its sign. */
export function signedPercent(fraction: string): string {
  const value = Number(fraction) * 100;
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/** Text colour for a gain, a loss or nothing; the sign says it too. */
export function gainTone(value: string): string {
  const n = Number(value);
  return n > 0 ? "text-up" : n < 0 ? "text-down" : "text-fg";
}

export function text(value: unknown): string {
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}
