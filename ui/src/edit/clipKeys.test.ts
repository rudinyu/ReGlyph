import { describe, expect, it } from "vitest";
import { clipKey, pastePlace } from "./clipKeys";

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

describe("pastePlace", () => {
  const part = { left: 280, top: 640, width: 200, height: 40 };
  it("centres the paste on the pointer on the page", () => {
    expect(pastePlace([500, 300], part, true)).toEqual([400, 280]);
  });
  it("puts a paste from the button just below the part, not where the pointer left the page", () => {
    expect(pastePlace(null, part, true)).toEqual([280, 688]);
  });
  it("puts it where the part is on its page when pasted on another", () => {
    expect(pastePlace(null, part, false)).toEqual([280, 640]);
  });
});
