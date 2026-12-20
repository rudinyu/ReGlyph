import { describe, expect, it } from "vitest";
import { clipKey } from "./clipKeys";

const k = (key: string, mods: Partial<{ metaKey: boolean; ctrlKey: boolean; altKey: boolean; isComposing: boolean }> = {}) =>
  ({ key, metaKey: false, ctrlKey: false, ...mods });

describe("clipKey", () => {
  it("takes the clipboard keys with ⌘ on a Mac and Ctrl elsewhere", () => {
    expect(clipKey(k("c", { metaKey: true }), true, false)).toBe("copy");
    expect(clipKey(k("x", { metaKey: true }), true, false)).toBe("cut");
    expect(clipKey(k("v", { metaKey: true }), true, false)).toBe("paste");
    expect(clipKey(k("V", { ctrlKey: true }), false, false)).toBe("paste");
    expect(clipKey(k("c", { ctrlKey: true }), true, false)).toBeNull();  // Ctrl+C on a Mac is not copy
    expect(clipKey(k("c", { metaKey: true }), false, false)).toBeNull();
  });

  it("erases with Delete or Backspace, applies with Enter, closes with Esc", () => {
    expect(clipKey(k("Delete"), true, false)).toBe("erase");
    expect(clipKey(k("Backspace"), false, false)).toBe("erase");
    expect(clipKey(k("Enter"), true, false)).toBe("apply");
    expect(clipKey(k("Escape"), true, false)).toBe("close");
    expect(clipKey(k("Backspace", { metaKey: true }), true, false)).toBeNull();
    expect(clipKey(k("a"), true, false)).toBeNull();
  });

  it("leaves the keys to a text box and to an input method", () => {
    expect(clipKey(k("Backspace"), true, true)).toBeNull();
    expect(clipKey(k("v", { metaKey: true }), true, true)).toBeNull();
    expect(clipKey(k("Escape"), true, true)).toBe("close");
    expect(clipKey(k("Enter", { isComposing: true }), true, false)).toBeNull();
  });
});
