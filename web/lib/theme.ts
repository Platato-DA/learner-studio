// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
/**
 * Theme persistence utilities
 * Handles light/dark theme with localStorage fallback and system preference detection
 */

import { browserStorage } from "@/shared/storage";

export type Theme = "light" | "dark" | "glass" | "snow";

export const THEME_STORAGE_KEY = "deeptutor-theme";
const RECENT_DARK_THEME = "deeptutor-theme-last-dark";
const RECENT_LIGHT_THEME = "deeptutor-theme-last-light";

export function isDarkTheme(theme: Theme): boolean {
  return theme === "dark" || theme === "glass";
}

function parseTheme(value: unknown): Theme | null {
  return value === "light" || value === "dark" || value === "glass" || value === "snow" ? value : null;
}

function rememberTheme(theme: Theme): void {
  browserStorage.writeRaw("local", isDarkTheme(theme) ? RECENT_DARK_THEME : RECENT_LIGHT_THEME, theme);
}

type ThemeChangeListener = (theme: Theme) => void;
const themeListeners = new Set<ThemeChangeListener>();

/**
 * Subscribe to theme changes
 */
export function subscribeToThemeChanges(
  listener: ThemeChangeListener,
): () => void {
  themeListeners.add(listener);
  return () => themeListeners.delete(listener);
}

/**
 * Notify all listeners of theme change
 */
function notifyThemeChange(theme: Theme): void {
  themeListeners.forEach((listener) => listener(theme));
}

/**
 * Get the stored theme from localStorage
 */
export function getStoredTheme(): Theme | null {
  if (typeof window === "undefined") return null;

  try {
    return parseTheme(browserStorage.readRaw("local", THEME_STORAGE_KEY));
  } catch (e) {
    // Silently fail - localStorage may be disabled
  }

  return null;
}

/**
 * Save theme to localStorage
 */
export function saveThemeToStorage(theme: Theme): boolean {
  if (typeof window === "undefined") return false;

  try {
    return browserStorage.writeRaw("local", THEME_STORAGE_KEY, theme);
  } catch (e) {
    // Silently fail - localStorage may be disabled or full
    return false;
  }
}

/**
 * Get system preference for theme.
 * Light systems get "snow" (the pure-white Default theme); dark systems
 * get "dark". Must stay in sync with the inline ThemeScript fallback.
 */
export function getSystemTheme(): Theme {
  if (typeof window === "undefined") return "snow";

  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "snow";
}

/**
 * Sync the desktop native window chrome through the Tauri bridge.
 * In a plain browser the bridge is absent and this is a no-op.
 */
export function syncNativeWindowTheme(theme: Theme): void {
  if (typeof window === "undefined") return;

  const invoke = (window as typeof window & {
    __TAURI__?: { core?: { invoke?: (command: string, args?: Record<string, unknown>) => Promise<unknown> } };
  }).__TAURI__?.core?.invoke;
  if (typeof invoke === "function") {
    void invoke("desktop_set_window_theme", {
      theme: isDarkTheme(theme) ? "dark" : "light",
    }).catch(() => undefined);
  }
}

/**
 * Apply theme to document
 */
export function applyThemeToDocument(theme: Theme): void {
  if (typeof document === "undefined") return;

  syncNativeWindowTheme(theme);

  const html = document.documentElement;

  html.classList.remove("dark", "theme-glass", "theme-snow");

  if (theme === "dark") {
    html.classList.add("dark");
  } else if (theme === "glass") {
    html.classList.add("dark", "theme-glass");
  } else if (theme === "snow") {
    html.classList.add("theme-snow");
  }
}

/**
 * Initialize theme on app startup
 * Priority: localStorage > system preference (snow on light systems, dark on dark)
 */
export function initializeTheme(): Theme {
  // Check localStorage first
  const stored = getStoredTheme();
  if (stored) {
    applyThemeToDocument(stored);
    return stored;
  }

  // Fall back to system preference
  const systemTheme = getSystemTheme();
  applyThemeToDocument(systemTheme);
  return systemTheme;
}

/**
 * Set theme and persist it
 */
export function setTheme(theme: Theme): void {
  applyThemeToDocument(theme);
  saveThemeToStorage(theme);
  rememberTheme(theme);
  notifyThemeChange(theme);
}

/** Paint the account default without turning it into a browser choice. */
export function adoptAccountTheme(value: unknown): void {
  const theme = parseTheme(value);
  if (!theme || getStoredTheme()) return;
  applyThemeToDocument(theme);
  notifyThemeChange(theme);
}

/** Resolve the next family while keeping the last selected palette in each family. */
export function resolveToggledTheme(current: Theme): Theme {
  const active = getStoredTheme() ?? current;
  rememberTheme(active);
  const toDark = !isDarkTheme(active);
  const saved = parseTheme(browserStorage.readRaw("local", toDark ? RECENT_DARK_THEME : RECENT_LIGHT_THEME));
  const fallback = toDark ? "dark" : "snow";
  return saved && isDarkTheme(saved) === toDark ? saved : fallback;
}

/** Switch families while keeping the last selected palette in each family. */
export function toggleTheme(current: Theme): void {
  setTheme(resolveToggledTheme(current));
}
