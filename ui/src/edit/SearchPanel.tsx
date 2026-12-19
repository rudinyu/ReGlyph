import { useEffect, useRef, useState } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, FindMatch, OcrFindMatch, ReplaceOutcome } from "../rpc/protocol.gen";
import { coreText, errorText, t } from "../i18n";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { ImageMatches, useImageSearch } from "./ImageMatches";
import { setPreferredFallbackFont, usePreferredFallbackFont } from "./fallbackFontPreference";

interface Props {
  info: DocumentInfo;
  page: number;
  revs: Record<number, number>;
  onMatches: (m: FindMatch[]) => void;
  onImageMatches: (m: OcrFindMatch[]) => void;
  /** Open a match in an image: its line is edited there. */
  onOpenImage: (m: OcrFindMatch, script: string) => void;
  onGoTo: (page: number) => void;
  onApplied: (c: Changes) => void;
  onClose: () => void;
}

/**
 * Find and replace in native PDF text (plan section 12), with a batch preview:
 * every match is checked first and only those that pass are replaced, together,
 * as one undo step. Text in images is found too (``ImageMatches``) and replaced
 * there apart, checked and applied the same way.
 */
type SearchArgs = { query: string; case_sensitive: boolean; pages: number[] | null; regex: boolean;
                    replacement: string | null };

export function SearchPanel({ info, page, revs, onMatches, onImageMatches, onOpenImage, onGoTo, onApplied, onClose }: Props) {
  const [query, setQuery] = useState("");
  const [replacement, setReplacement] = useState("");
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [regex, setRegex] = useState(false);
  const [thisPage, setThisPage] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const images = useImageSearch(info, page, revs, onImageMatches);
  const [matches, setMatches] = useState<FindMatch[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [checks, setChecks] = useState<ReplaceOutcome[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const preferredFont = usePreferredFallbackFont();
  // The search behind the last "Check all", so "Replace" acts on exactly the
  // matches that were checked, whatever the inputs or the page are now.
  const checkedSearch = useRef<SearchArgs | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => () => onMatches([]), []); // eslint-disable-line react-hooks/exhaustive-deps

  // A regex search expands the replacement per match in the core (Python's
  // regex syntax, groups taken from the original text), so the matches are
  // read again with the replacement as it is now.
  function searchArgs(withReplacement: boolean): SearchArgs {
    return { query, case_sensitive: caseSensitive, pages: thisPage ? [page] : null, regex,
             replacement: regex && withReplacement ? replacement : null };
  }

  async function search(withReplacement: boolean, args = searchArgs(withReplacement)): Promise<FindMatch[]> {
    const r = await call("edit.find", { doc_id: info.doc_id, ...args });
    setMatches(r.matches); setTruncated(r.truncated); onMatches(r.matches);
    return r.matches;
  }

  // Anything that changes what a search would find makes the last check stale.
  useEffect(() => { setChecks(null); }, [caseSensitive, thisPage]);
  useEffect(() => { if (thisPage) setChecks(null); }, [page]); // eslint-disable-line react-hooks/exhaustive-deps

  async function find() {
    if (!query) return;
    setBusy(true); setChecks(null); setNote("");
    try {
      const found = info.kind === "pdf" ? await search(regex && replacement !== "") : [];
      if (found.length) onGoTo(found[0].selection.page);
      const { query: q, case_sensitive, regex: rx, pages } = searchArgs(false);
      const pictured = await images.search({ query: q, case_sensitive, regex: rx, uncertain: uncertain && !rx, pages });
      if (!found.length && pictured.length) onGoTo(pictured[0].page);
    } catch (e) {
      setMatches(null); onMatches([]); images.clear();
      setNote(errorText(e));
    } finally { setBusy(false); }
  }

  async function replaceAll(dry: boolean, acknowledge = false, selectedFont = preferredFont) {
    if (!matches?.length) return;
    setBusy(true);
    try {
      let current = matches;
      if (regex) {
        // checking reads the matches as the inputs are now; replacing re-reads
        // the ones that were checked (their replacements are expanded again)
        const args = dry ? searchArgs(true) : checkedSearch.current;
        if (!args) return;
        current = await search(true, args);
        if (dry) checkedSearch.current = args;
        else if (current.length !== checks?.length) {
          setChecks(null);
          setNote(t("searchChanged"));
          return;
        }
      }
      if (!current.length) return;
      const r = await call("edit.replace_all", { doc_id: info.doc_id, selections: current.map((m) => m.selection),
                                                 text: replacement,
                                                 texts: regex ? current.map((m) => m.replacement ?? replacement) : null,
                                                 dry_run: dry, acknowledge_signature: acknowledge,
                                                 preferred_font: selectedFont });
      setChecks(r.results);
      if (!dry && r.changes) {
        const n = r.results.filter((x) => x.edit_id).length;
        onApplied(r.changes);
        setNote(t("replacedN", { n, total: current.length }));
        setMatches(null); setChecks(null); onMatches([]);
      }
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(false);
          return replaceAll(dry, true, selectedFont);
        }
      } else setNote(errorText(e));
    } finally { setBusy(false); }
  }

  const okCount = checks?.filter((c) => c.status === "ok").length ?? 0;
  const needsFallbackChoice = checks?.some((c) => c.fallback_font || c.status === "missing_glyph") ?? false;

  function changePreferredFont(font: string | null) {
    setPreferredFallbackFont(font);
    if (checks?.some((c) => c.fallback_font || c.status === "missing_glyph")) {
      void replaceAll(true, false, font);
    }
  }

  return (
    <aside className="history search" aria-label={t("search")}>
      <div className="history-head">
        <strong>{t("search")}</strong>
        <span className="spacer" />
        <button onClick={onClose} aria-label={t("close")}>×</button>
      </div>
      <div className="search-form">
        <input ref={input} value={query} placeholder={t("findPlaceholder")} aria-label={t("findPlaceholder")}
          onChange={(e) => { setQuery(e.target.value); setChecks(null); }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) void find(); }} />
        <input value={replacement} placeholder={t("replacePlaceholder")} aria-label={t("replacePlaceholder")}
          onChange={(e) => { setReplacement(e.target.value); setChecks(null); }} />
        <label><input type="checkbox" checked={caseSensitive} onChange={(e) => setCaseSensitive(e.target.checked)} />
          {" "}{t("caseSensitive")}</label>
        <label><input type="checkbox" checked={thisPage} onChange={(e) => setThisPage(e.target.checked)} />
          {" "}{t("thisPageOnly")}</label>
        <label><input type="checkbox" checked={regex}
          onChange={(e) => { setRegex(e.target.checked); setMatches(null); setChecks(null); onMatches([]); images.clear(); }} />
          {" "}{t("regex")}</label>
        {!regex && <label title={t("imageUncertainHint")}><input type="checkbox" checked={uncertain}
          onChange={(e) => setUncertain(e.target.checked)} />{" "}{t("imageUncertainOption")}</label>}
        {regex && <p className="muted">{t("regexHint")}</p>}
        <div className="row">
          <button onClick={() => void find()} disabled={!query || busy}>{t("find")}</button>
          <button onClick={() => void replaceAll(true)} disabled={!matches?.length || busy}>{t("checkAll")}</button>
          <button className="primary" disabled={!checks || okCount === 0 || busy}
            onClick={() => void replaceAll(false)}>{checks ? t("replaceAllN", { n: okCount }) : t("replaceAll")}</button>
        </div>
        {needsFallbackChoice && <FallbackFontSelect text={replacement} preferredFont={preferredFont}
          onChange={changePreferredFont} disabled={busy} />}
      </div>
      {note && <p className="muted">{note}</p>}
      {matches && (
        <>
          <p className="muted">{t("matchesN", { n: matches.length })}{truncated ? " +" : ""}</p>
          <ol className="matches">
            {matches.map((m, i) => {
              const s = m.selection;
              const at = m.context_start ?? 0;
              const to = at + s.end - s.start;
              const c = checks?.[i];
              return (
                <li key={`${s.page}_${s.op}_${s.start}`}>
                  <button className="link" onClick={() => onGoTo(s.page)}>{t("pageN", { n: s.page + 1 })}</button>
                  <span className="ctx">{m.context.slice(Math.max(0, at - 12), at)}
                    <mark>{m.context.slice(at, to)}</mark>{m.context.slice(to, to + 12)}</span>
                  {regex && m.replacement != null && <span className="ctx">→ {m.replacement}</span>}
                  {c && <span className={`badge ${c.status === "ok" ? "ok" : "warn"}`}
                    title={coreText(c.detail)}>{t(`status_${c.status}` as const)}</span>}
                </li>
              );
            })}
          </ol>
        </>
      )}
      <ImageMatches search={images} onOpen={onOpenImage} replacement={regex ? null : replacement} onApplied={onApplied} />
    </aside>
  );
}
