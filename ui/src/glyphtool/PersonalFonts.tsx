// Personal fonts (personal data plan B2): a style of the glyph library with enough
// digits, letters and punctuation is made into a font file the font index reads, so
// font matching can choose it. Shown in the glyph library tool (``tool``) and, more
// plainly, in ReGlyph's Plugins panel.
import { useEffect, useState } from "react";
import { ask } from "../dialogs";
import { call } from "../rpc/client";
import type { GlyphsFonts } from "../rpc/protocol.gen";
import { errorText, t } from "../i18n";

const MIN_CHARS = 16;  // glyph_font.MIN_CHARS

export function PersonalFonts({ tool, reload, disabled, onNote }: {
  tool: boolean;
  reload: unknown;  // fetched again when this changes (the library's samples)
  disabled?: boolean;
  onNote: (kind: "ok" | "error", text: string) => void;
}) {
  const [data, setData] = useState<GlyphsFonts | null>(null);
  const [making, setMaking] = useState<string | null>(null);
  useEffect(() => {
    void call("glyphs.fonts", {}).then(setData).catch((e) => onNote("error", errorText(e)));
  }, [reload]);  // eslint-disable-line react-hooks/exhaustive-deps

  const make = (group: string) => {
    setMaking(group);
    call("glyphs.make_font", { group })
      .then((d) => {
        setData(d);
        const f = d.fonts.find((x) => x.group === group);
        if (f) onNote("ok", t("gtFontDone", { family: f.family, n: [...f.chars].length }));
      })
      .catch((e) => onNote("error", errorText(e)))
      .finally(() => setMaking(null));
  };
  const remove = async (path: string, family: string) => {
    if (!(await ask(t("gtFontDeleteAsk", { family }), { title: t("gtFonts"), kind: "warning" }))) return;
    call("glyphs.delete_font", { path }).then(setData).catch((e) => onNote("error", errorText(e)));
  };

  if (!data) return null;
  const fontOf = new Map(data.fonts.map((f) => [f.group, f]));
  const styles = new Set(data.styles.map((s) => s.id));
  const orphans = data.fonts.filter((f) => !styles.has(f.group));
  const busy = disabled || making !== null;
  const btn = (extra = "") => (tool ? `gt-btn small ${extra}`.trim() : extra || undefined);

  const rows = [
    ...data.styles.map((s) => {
      const f = fontOf.get(s.id);
      return (
        <li key={s.id}>
          <div className={tool ? "gt-font-main" : "font-main"}>
            <span className={tool ? "gt-folder-name" : undefined}>{t("gtFontStyle", { id: s.id })}</span>
            <span className={tool ? "gt-folder-path" : "muted"}>
              {t("gtFontCounts", { digits: s.digits, upper: s.upper, lower: s.lower })}
              {f && <> · {f.family}</>}
            </span>
          </div>
          {f && <span className={tool ? "gt-badge" : "muted"}>{t("gtFontMade")}</span>}
          {making === s.id
            ? <span className={tool ? "gt-muted" : "muted"}>{t("gtFontMaking")}</span>
            : s.ready
              ? <button className={btn(f ? "" : "primary")} disabled={busy} onClick={() => make(s.id)}>
                  {f ? t("gtFontRemake") : t("gtFontMake")}</button>
              : <span className={tool ? "gt-muted" : "muted"}>{t("gtFontNeed", { n: MIN_CHARS - [...s.chars].length })}</span>}
          {f && <button className={btn("danger")} disabled={busy} onClick={() => void remove(f.path, f.family)}>{t("gtFontDelete")}</button>}
        </li>
      );
    }),
    ...orphans.map((f) => (
      <li key={f.path}>
        <div className={tool ? "gt-font-main" : "font-main"}>
          <span className={tool ? "gt-folder-name" : undefined}>{f.family}</span>
          <span className={tool ? "gt-folder-path" : "muted"}>{t("gtFontOrphan")}</span>
        </div>
        <button className={btn("danger")} disabled={busy} onClick={() => void remove(f.path, f.family)}>{t("gtFontDelete")}</button>
      </li>
    )),
  ];

  if (!tool) {
    return (
      <div className="personal-fonts">
        <h4>{t("gtFonts")}</h4>
        <p className="muted">{t("gtFontsHint")}</p>
        {rows.length ? <ul>{rows}</ul> : <p className="muted">{t("gtFontsEmpty")}</p>}
      </div>
    );
  }
  return (
    <section className="gt-card">
      <div className="gt-card-head">
        <div>
          <h2>{t("gtFonts")}</h2>
          <p>{t("gtFontsHint")}</p>
        </div>
      </div>
      {rows.length ? <ul className="gt-folders gt-fonts">{rows}</ul> : <p className="gt-muted">{t("gtFontsEmpty")}</p>}
      <div className="gt-field">
        <span className="gt-field-label">{t("gtLocation")}</span>
        <code className="gt-path">{data.folder}</code>
      </div>
    </section>
  );
}
