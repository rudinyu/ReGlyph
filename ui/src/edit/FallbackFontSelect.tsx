import { useEffect, useState } from "react";
import { call, ErrorCode, RpcError } from "../rpc/client";
import type { FontChoice } from "../rpc/protocol.gen";
import { t } from "../i18n";

interface Props {
  text: string;
  preferredFont: string | null;
  onChange: (font: string | null) => void;
  disabled?: boolean;
  label?: string;
}

export function FallbackFontSelect({ text, preferredFont, onChange, disabled = false, label }: Props) {
  const [faces, setFaces] = useState<FontChoice[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const abort = new AbortController();
    setLoaded(false);
    call("fonts.covering", { text }, { signal: abort.signal })
      .then((result) => {
        if (!abort.signal.aborted) {
          setFaces(result.faces);
          setLoaded(true);
        }
      })
      .catch((error) => {
        if (!abort.signal.aborted && !(error instanceof RpcError && error.code === ErrorCode.CANCELLED)) {
          setFaces([]);
          setLoaded(true);
        }
      });
    return () => abort.abort();
  }, [text]);

  const unavailable = preferredFont !== null && loaded &&
    !faces.some((face) => face.postscript_name === preferredFont);
  return (
    <label className="row small fallback-font-select">
      {label ?? t("fallbackFontPreference")}{" "}
      <select value={preferredFont ?? ""} disabled={disabled}
        onChange={(event) => onChange(event.target.value || null)}>
        <option value="">{t("fallbackAutomatic")}</option>
        {preferredFont && unavailable && (
          <option value={preferredFont}>{preferredFont} · {t("fallbackFontUnavailable")}</option>
        )}
        {preferredFont && !loaded && (
          <option value={preferredFont}>{preferredFont} · {t("fallbackFontsLoading")}</option>
        )}
        {faces.map((face) => (
          <option key={face.postscript_name} value={face.postscript_name}>
            {[face.family, face.style].filter(Boolean).join(" ")} ({face.postscript_name})
          </option>
        ))}
      </select>
    </label>
  );
}
