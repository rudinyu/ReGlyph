import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from "react";
import { createPortal } from "react-dom";

/**
 * Right-click menus: one item list at the pointer, drawn by the UI (the
 * WebView's own menu is turned off outside text fields). Closes on a choice,
 * Escape, a click elsewhere, scrolling or leaving the window.
 */
export type MenuItem =
  | { label: string; onSelect: () => void; disabled?: boolean; checked?: boolean; swatch?: string; keys?: string }
  | "-";

export interface Menu { x: number; y: number; title?: string; items: MenuItem[] }

/** A menu for this right-click (its default menu prevented), or null to keep the click as it is. */
export function menuAt(e: ReactMouseEvent | MouseEvent, items: MenuItem[], title?: string): Menu {
  e.preventDefault();
  e.stopPropagation();
  return { x: e.clientX, y: e.clientY, title, items };
}

export function ContextMenu({ menu, onClose }: { menu: Menu | null; onClose: () => void }) {
  const el = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const close = useRef(onClose);
  close.current = onClose;

  // kept inside the window: flipped to the left or up when it would run off
  useLayoutEffect(() => {
    if (!menu || !el.current) { setPos(null); return; }
    const r = el.current.getBoundingClientRect();
    const left = menu.x + r.width > window.innerWidth - 4 ? Math.max(4, menu.x - r.width) : menu.x;
    const top = menu.y + r.height > window.innerHeight - 4 ? Math.max(4, menu.y - r.height) : menu.y;
    setPos({ left, top });
  }, [menu]);

  // the first item takes the keys once the menu is placed (a hidden one cannot be focused)
  useEffect(() => {
    if (pos) el.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
  }, [pos]);

  useEffect(() => {
    if (!menu) return undefined;
    const outside = (e: Event) => { if (!el.current?.contains(e.target as Node)) close.current(); };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close.current(); return; }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      e.stopPropagation();
      const items = [...(el.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
      if (!items.length) return;
      const at = items.indexOf(document.activeElement as HTMLButtonElement);
      const next = e.key === "ArrowDown" ? (at + 1) % items.length : (at - 1 + items.length) % items.length;
      items[next].focus();
    };
    const away = () => close.current();
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("contextmenu", outside, true);
    window.addEventListener("keydown", key, true);
    window.addEventListener("wheel", away, { passive: true });
    window.addEventListener("resize", away);
    window.addEventListener("blur", away);
    return () => {
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("contextmenu", outside, true);
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("wheel", away);
      window.removeEventListener("resize", away);
      window.removeEventListener("blur", away);
    };
  }, [menu]);

  if (!menu) return null;
  return createPortal(
    <div ref={el} className="context-menu" role="menu" aria-label={menu.title}
      style={pos ?? { left: menu.x, top: menu.y, visibility: "hidden" }}
      onContextMenu={(e) => e.preventDefault()} onClick={(e) => e.stopPropagation()}>
      {menu.title && <div className="context-menu-title">{menu.title}</div>}
      {menu.items.map((it, i) => it === "-"
        ? <div key={i} className="context-menu-sep" role="separator" />
        : (
          <button key={i} role={it.checked === undefined ? "menuitem" : "menuitemcheckbox"}
            aria-checked={it.checked} disabled={it.disabled}
            onClick={() => { close.current(); it.onSelect(); }}>
            <span className="context-menu-mark">{it.checked ? "✓" : it.swatch
              ? <span className="swatch" style={{ background: it.swatch }} /> : ""}</span>
            <span className="context-menu-label">{it.label}</span>
            {it.keys && <kbd>{it.keys}</kbd>}
          </button>
        ))}
    </div>,
    document.body,
  );
}
