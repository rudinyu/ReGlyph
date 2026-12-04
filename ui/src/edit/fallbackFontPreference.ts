import { useSyncExternalStore } from "react";

const STORAGE_KEY = "reglyph.preferredFallbackFont";
const listeners = new Set<() => void>();
let saved: string | null | undefined;

function snapshot(): string | null {
  if (saved === undefined) {
    try {
      saved = typeof window === "undefined" ? null : window.localStorage.getItem(STORAGE_KEY);
    } catch {
      saved = null;
    }
  }
  return saved;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setPreferredFallbackFont(value: string | null): void {
  saved = value;
  try {
    if (typeof window !== "undefined") {
      if (value) window.localStorage.setItem(STORAGE_KEY, value);
      else window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // Keep the in-memory preference for this run if storage is unavailable.
  }
  for (const listener of listeners) listener();
}

export function usePreferredFallbackFont(): string | null {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}
