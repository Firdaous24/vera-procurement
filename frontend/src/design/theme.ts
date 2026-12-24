import { useEffect, useState } from "react";
import { reducedMotion } from "./celebrate";

export type Theme = "light" | "dark";

const storageKey = "eva.theme";

export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(initialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  function toggle() {
    const next = theme === "light" ? "dark" : "light";
    try {
      localStorage.setItem(storageKey, next);
    } catch {
      // The choice then only lasts until the page is closed.
    }
    const change = () => {
      document.documentElement.dataset.theme = next;
      setTheme(next);
    };
    const page = document as Document & { startViewTransition?: (update: () => void) => unknown };
    if (page.startViewTransition && !reducedMotion()) page.startViewTransition(change);
    else change();
  }

  return [theme, toggle];
}

export function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Follow the system when the choice cannot be read.
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
