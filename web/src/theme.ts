import { useCallback, useEffect, useState } from "react";

export type Theme = "dark" | "light";

const STORE_KEY = "ai-trader.theme";

function storedTheme(): Theme {
  try {
    const saved = localStorage.getItem(STORE_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // storage blocked: use the default
  }
  return "dark";
}

/** Dark by default; the choice is remembered on this device only. */
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(storedTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(STORE_KEY, theme);
    } catch {
      // storage blocked: the theme still applies for this visit
    }
  }, [theme]);
  const toggle = useCallback(
    () => setTheme((current) => (current === "dark" ? "light" : "dark")),
    [],
  );
  return [theme, toggle];
}

/** The theme on <html>, kept current when the user switches it. */
function documentTheme(): Theme {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function useDocumentTheme(): Theme {
  const [theme, setTheme] = useState<Theme>(documentTheme);
  useEffect(() => {
    const observer = new MutationObserver(() => setTheme(documentTheme()));
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => observer.disconnect();
  }, []);
  return theme;
}
