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

export function text(value: unknown): string {
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}
