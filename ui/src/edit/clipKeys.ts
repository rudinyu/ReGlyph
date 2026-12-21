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

/** Where a paste lands (CSS px, its top-left): centred on the pointer when it is on the page;
 * otherwise (the Paste button) just below the part on its own page, or where the part is on
 * its page when pasted on another. Never where the pointer last left the page: that is beside
 * the panel, which then hides the paste. */
export function pastePlace(here: [number, number] | null, held: { left: number; top: number; width: number; height: number },
  ownPage: boolean): [number, number] {
  if (here) return [here[0] - held.width / 2, here[1] - held.height / 2];
  return ownPage ? [held.left, held.top + held.height + 8] : [held.left, held.top];
}
