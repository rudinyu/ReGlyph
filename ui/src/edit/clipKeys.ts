/** What a key does in the clip tool (Copy part): the usual clipboard keys, on the part framed. */
export type ClipKey = "copy" | "cut" | "paste" | "erase" | "apply" | "close" | null;

export interface KeyLike {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey?: boolean;
  isComposing?: boolean;
}

/** ⌘C / Ctrl+C copies, ⌘X / Ctrl+X cuts, ⌘V / Ctrl+V pastes where the pointer is, Delete or
 * Backspace erases the part, Enter applies, Esc closes. ``inField``: typing in a box, where
 * the keys are the box's own (Esc still closes). */
export function clipKey(e: KeyLike, isMac: boolean, inField: boolean): ClipKey {
  if (e.isComposing) return null;  // an input method is choosing a character
  if (e.key === "Escape") return "close";
  if (inField || e.altKey) return null;
  const mod = isMac ? e.metaKey : e.ctrlKey;
  const other = isMac ? e.ctrlKey : e.metaKey;
  if (mod && !other) {
    const k = e.key.toLowerCase();
    return k === "c" ? "copy" : k === "x" ? "cut" : k === "v" ? "paste" : null;
  }
  if (e.metaKey || e.ctrlKey) return null;
  if (e.key === "Delete" || e.key === "Backspace") return "erase";
  if (e.key === "Enter") return "apply";
  return null;
}
