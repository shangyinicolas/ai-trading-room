import { breatheDelay, lookOf, zoneOf } from "./look";

type Props = {
  roleId: string;
  size?: "md" | "sm";
  speaking?: boolean;
  dimmed?: boolean;
};

/** Faceless office figure: head sits directly on the collar, no neck, no face. */
export function Person({ roleId, size = "md", speaking, dimmed }: Props) {
  const zone = zoneOf(roleId);
  const look = lookOf(roleId);
  const color = `var(--zone-${zone})`;
  const w = size === "sm" ? 42 : 84;
  const h = size === "sm" ? 46 : 92;
  return (
    <svg
      aria-hidden="true"
      width={w}
      height={h}
      viewBox="0 0 84 92"
      overflow="visible"
      className="person-breathe"
      style={{ animationDelay: `${breatheDelay(roleId)}s` }}
      data-zone={zone}
      data-speaking={speaking ? "true" : undefined}
      data-state={dimmed ? "away" : undefined}
      opacity={dimmed ? 0.4 : 1}
    >
      {speaking && (
        <circle
          className="person-halo"
          cx="42"
          cy="44"
          r="24"
          fill="none"
          stroke={color}
          strokeWidth="2"
          data-part="halo"
        />
      )}
      <ellipse cx="42" cy="89" rx="22" ry="3.5" fill="#000" opacity="0.18" />
      {look.style === "long" && (
        <path
          d="M27 43 C27 28 34 25 42 25 C50 25 57 28 57 43 L58 66 L26 66 Z"
          fill={look.hair}
          className="person-hair"
        />
      )}
      <path
        d="M19 90 C19 67 27 58 42 58 C57 58 65 67 65 90 Z"
        fill={color}
        data-part="shirt"
      />
      <path
        d="M19 90 C19 67 27 58 42 58 L42 90 Z"
        fill="#ffffff"
        opacity="0.12"
      />
      <path d="M36 58 L42 65 L48 58 Z" fill="#ffffff" opacity="0.85" />
      {look.tie && (
        <path
          d="M41 63 L43 63 L44.5 76 L42 79 L39.5 76 Z"
          fill="#1d2a3a"
          opacity="0.85"
        />
      )}
      <circle cx="42" cy="44" r="14" fill={look.skin} data-part="head" />
      <path
        d="M42 30 A14 14 0 0 1 42 58 A11 14 0 0 0 42 30 Z"
        fill="#000"
        opacity="0.06"
      />
      <path
        d="M27.5 44 C27.5 31 34 27.5 42 27.5 C50 27.5 56.5 31 56.5 44 C53 36 48 34 42 34 C36 34 31 36 27.5 44 Z"
        fill={look.hair}
        className="person-hair"
      />
      {look.style === "bun" && (
        <circle
          cx="42"
          cy="25"
          r="5.5"
          fill={look.hair}
          className="person-hair"
        />
      )}
    </svg>
  );
}
