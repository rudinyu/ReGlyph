import { useEffect, useRef, useState } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, FindMatch, OcrFindMatch, ReplaceOutcome } from "../rpc/protocol.gen";
import { coreText, errorText, t } from "../i18n";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { shownText } from "./shownText";
import { BatchProgress, ImageMatches, toggled, useImageSearch, type ConversionName, type Progress } from "./ImageMatches";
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
 *
 * The other tab converts between Traditional and Simplified the same way: what
 * would change is listed with its new form, and a place unticked is left alone.
 * Nothing is converted unless it is asked for here.
 */
type SearchArgs = { query: string; case_sensitive: boolean; pages: number[] | null; regex: boolean;
                    replacement: string | null; convert: ConversionName | null };

/** The conversion for a direction, with or without changing words (軟體 / 软件) too. */
export function conversionName(toSimplified: boolean, words: boolean): ConversionName {
  return toSimplified ? (words ? "tw2sp" : "tw2s") : (words ? "s2twp" : "s2tw");
}

export function SearchPanel({ info, page, revs, onMatches, onImageMatches, onOpenImage, onGoTo, onApplied, onClose }: Props) {
  const [query, setQuery] = useState("");
  const [replacement, setReplacement] = useState("");
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [regex, setRegex] = useState(false);
  const [thisPage, setThisPage] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [converting, setConverting] = useState(false);
  const [toSimplified, setToSimplified] = useState(true);
  const [words, setWords] = useState(true);
  const [skipped, setSkipped] = useState<ReadonlySet<number>>(new Set());
  const images = useImageSearch(info, page, revs, onImageMatches);
  const [matches, setMatches] = useState<FindMatch[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [checks, setChecks] = useState<ReplaceOutcome[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [batch, setBatch] = useState<Progress | null>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const [note, setNote] = useState("");
  const preferredFont = usePreferredFallbackFont();
  const around = converting ? 6 : 12;  // characters shown on either side; a conversion's list is long
  const perMatch = regex || converting;  // each match has its own new text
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
    const pages = thisPage ? [page] : null;
    if (converting) {
      return { query: "", case_sensitive: true, pages, regex: false, replacement: null,
               convert: conversionName(toSimplified, words) };
    }
    return { query, case_sensitive: caseSensitive, pages, regex,
             replacement: regex && withReplacement ? replacement : null, convert: null };
  }

  async function search(withReplacement: boolean, args = searchArgs(withReplacement)): Promise<FindMatch[]> {
    const r = await call("edit.find", { doc_id: info.doc_id, ...args });
    setMatches(r.matches); setTruncated(r.truncated); onMatches(r.matches); setSkipped(new Set());
    return r.matches;
  }

  // Anything that changes what a search would find makes the last check stale.
  useEffect(() => { setChecks(null); }, [caseSensitive, thisPage]);
  useEffect(() => { if (thisPage) setChecks(null); }, [page]); // eslint-disable-line react-hooks/exhaustive-deps

  /** What was found belongs to the other tab, or to another conversion. */
  function reset() { setMatches(null); setChecks(null); setNote(""); onMatches([]); images.clear(); }

  async function find() {
    if (!query && !converting) return;
    setBusy(true); setChecks(null); setNote("");
    try {
      const found = info.kind === "pdf" ? await search(regex && replacement !== "") : [];
      if (found.length) onGoTo(found[0].selection.page);
      const { query: q, case_sensitive, regex: rx, pages, convert } = searchArgs(false);
      const pictured = await images.search({ query: q, case_sensitive, regex: rx, pages, convert,
                                             uncertain: uncertain && !rx && !convert });
      if (!found.length && pictured.length) onGoTo(pictured[0].page);
    } catch (e) {
      setMatches(null); onMatches([]); images.clear();
      setNote(errorText(e));
    } finally { setBusy(false); }
  }

  async function replaceAll(dry: boolean, acknowledge = false, selectedFont = preferredFont) {
    if (!matches?.length) return;
    const mine = new AbortController();
    abort.current = mine;
    setBusy(true); setNote("");
    try {
      // a check looks at every place; ticking one off later needs no new check
      const kept = matches.map((_, i) => i).filter((i) => dry || !converting || !skipped.has(i));
      let current = kept.map((i) => matches[i]);
      if (regex && !converting) {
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
      setBatch({ done: 0, total: 0 });
      const r = await call("edit.replace_all", { doc_id: info.doc_id, selections: current.map((m) => m.selection),
                                                 text: converting ? "" : replacement,
                                                 texts: perMatch ? current.map((m) => m.replacement ?? replacement) : null,
                                                 dry_run: dry, acknowledge_signature: acknowledge,
                                                 preferred_font: selectedFont },
                           { signal: mine.signal, onProgress: (p) => setBatch({ done: p.done, total: p.total }) });
      setChecks(dry || !converting ? r.results : null);  // applied without the unticked: not in step with the list
      if (!dry && r.changes) {
        const n = r.results.filter((x) => x.edit_id).length;
        onApplied(r.changes);
        setNote(t("replacedN", { n, total: current.length }));
        setMatches(null); setChecks(null); onMatches([]);
      }
    } catch (e) {
      if (mine.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) return;
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(false); setBatch(null);
          return replaceAll(dry, true, selectedFont);
        }
      } else setNote(errorText(e));
    } finally {
      if (abort.current === mine) abort.current = null;
      setBusy(false); setBatch(null);
    }
  }

  const okCount = checks?.filter((c, i) => c.status === "ok" && !(converting && skipped.has(i))).length ?? 0;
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
        <strong>{converting ? t("convert") : t("search")}</strong>
        <span className="spacer" />
        <button onClick={onClose} aria-label={t("close")}>×</button>
      </div>
      <div className="segments" role="group" aria-label={t("search")}>
        <button aria-pressed={!converting} disabled={busy}
          onClick={() => { if (converting) { setConverting(false); reset(); } }}>{t("search")}</button>
        <button aria-pressed={converting} disabled={busy} title={t("convertHint")}
          onClick={() => { if (!converting) { setConverting(true); reset(); } }}>{t("convert")}</button>
      </div>
      <div className="search-form">
        {converting ? <>
          <label><input type="radio" name="convert-to" checked={toSimplified} disabled={busy}
            onChange={() => { setToSimplified(true); reset(); }} />{" "}{t("convertToHans")}</label>
          <label><input type="radio" name="convert-to" checked={!toSimplified} disabled={busy}
            onChange={() => { setToSimplified(false); reset(); }} />{" "}{t("convertToHant")}</label>
          <label title={t("convertWordsHint")}><input type="checkbox" checked={words} disabled={busy}
            onChange={(e) => { setWords(e.target.checked); reset(); }} />{" "}{t("convertWords")}</label>
          <label><input type="checkbox" checked={thisPage} onChange={(e) => setThisPage(e.target.checked)} />
            {" "}{t("thisPageOnly")}</label>
          <p className="muted">{t("convertHint")}</p>
        </> : <>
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
        </>}
        <div className="row">
          <button onClick={() => void find()} disabled={(!query && !converting) || busy}>
            {converting ? t("convertFind") : t("find")}</button>
          <button onClick={() => void replaceAll(true)} disabled={!matches?.length || busy}>{t("checkAll")}</button>
          <button className="primary" disabled={!checks || okCount === 0 || busy}
            onClick={() => void replaceAll(false)}>{converting ? (checks ? t("convertN", { n: okCount }) : t("convertDo"))
              : checks ? t("replaceAllN", { n: okCount }) : t("replaceAll")}</button>
        </div>
        {needsFallbackChoice && <FallbackFontSelect text={converting
          ? [...new Set((matches ?? []).flatMap((m) => [...(m.replacement ?? "")]))].join("") : replacement} preferredFont={preferredFont}
          onChange={changePreferredFont} disabled={busy} />}
      </div>
      {batch && <BatchProgress at={batch} start={t("working")} onCancel={() => abort.current?.abort()} />}
      {note && <p className="muted">{note}</p>}
      {matches && (
        <>
          <p className="muted">{t("matchesN", { n: matches.length })}{truncated ? " +" : ""}</p>
          <ol className="matches">
            {matches.map((m, i) => {
              const s = m.selection;
              const at = m.context_start ?? 0;
              const context = shownText(m.context);
              const to = at + s.end - s.start;
              const c = checks?.[i];
              return (
                <li key={`${s.page}_${s.op}_${s.start}`}>
                  {converting && <input type="checkbox" checked={!skipped.has(i)} aria-label={t("convertThis")}
                    title={t("convertThis")} onChange={() => setSkipped(toggled(skipped, i))} />}
                  <button className="link" onClick={() => onGoTo(s.page)}>{t("pageN", { n: s.page + 1 })}</button>
                  <span className="ctx">{context.slice(Math.max(0, at - around), at)}
                    <mark>{context.slice(at, to)}</mark>{context.slice(to, to + around)}</span>
                  {perMatch && m.replacement != null && <span className="ctx new">→ {m.replacement}</span>}
                  {c && <span className={`badge ${c.status === "ok" ? "ok" : "warn"}`}
                    title={coreText(c.detail)}>{t(`status_${c.status}` as const)}</span>}
                </li>
              );
            })}
          </ol>
        </>
      )}
      <ImageMatches search={images} onOpen={onOpenImage} replacement={regex && !converting ? null : replacement} converting={converting}
        onApplied={onApplied} />
    </aside>
  );
}
