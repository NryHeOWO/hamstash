import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
// [custom]
import { isValidTheme, resolveTheme } from "../custom/themes/registry";

// [custom] widened from "dark" | "light" to support custom theme registry ids
export type ThemeMode = string;

const STORAGE_KEY = "ui-theme";

function getInitialTheme(): ThemeMode {
  if (typeof window === "undefined") return "dark";
  const stored = window.localStorage.getItem(STORAGE_KEY);
  // [custom] validate stored theme against registry before falling back to system preference
  if (isValidTheme(stored)) return stored;
  return window.matchMedia("(prefers-color-scheme: light)").matches
    ? "light"
    : "dark";
}

interface ThemeContextValue {
  theme: ThemeMode;
  setTheme: (theme: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<ThemeMode>(getInitialTheme);

  // [custom] resolve unknown theme IDs back to "dark"
  const setTheme = (next: ThemeMode) => setThemeState(resolveTheme(next));

  useEffect(() => {
    // [custom] keep deleting dataset.theme on original "dark" so :root applies untouched
    if (theme === "dark") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = theme;
    }
    window.localStorage.setItem(STORAGE_KEY, theme);
  }, [theme]);

  return (
    <ThemeContext.Provider value={{ theme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used within a ThemeProvider");
  return ctx;
}
