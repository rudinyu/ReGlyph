import { useEffect, useRef, useState } from "react";
import { DocumentView, type DocumentViewHandle } from "./canvas/DocumentView";
import { core, exitApp, launchConfig, rpc, type DocumentInfo } from "./rpc/client";
import { runBench } from "./bench";
import { t } from "./i18n";

export function App() {
  const [path, setPath] = useState("");
  const [info, setInfo] = useState<DocumentInfo | null>(null);
  const [status, setStatus] = useState(t("coreStarting"));
  const [benchOut, setBenchOut] = useState<string | null>(null);
  const view = useRef<DocumentViewHandle>(null);

  async function open(p: string) {
    setStatus(t("loading"));
    try {
      const d = await core.open(p);
      setInfo(d);
      setStatus(t("pages", { n: d.page_count }));
    } catch (e) {
      setStatus(t("error", { msg: (e as Error).message }));
    }
  }

  useEffect(() => {
    launchConfig().then((cfg) => {
      setStatus("");
      setBenchOut(cfg.bench_out);
      if (cfg.open) { setPath(cfg.open); void open(cfg.open); }
    });
  }, []);

  useEffect(() => {
    if (!info || !benchOut) return;
    (async () => {
      // wait one tick so DocumentView has mounted and measured
      await new Promise((r) => setTimeout(r, 300));
      try {
        const report = await runBench(view.current!, info.page_count, (m) => void rpc("ui.log", { message: m }));
        await core.writeBenchReport(benchOut, report);
      } catch (e) {
        await rpc("ui.log", { message: `bench failed: ${(e as Error).stack ?? e}` });
      }
      await exitApp();
    })();
  }, [info, benchOut]);

  return (
    <div className="app">
      <div className="toolbar">
        <input value={path} placeholder={t("pathPlaceholder")} onChange={(e) => setPath(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && open(path)} />
        <button onClick={() => open(path)}>{t("open")}</button>
        <span className="status">{status}</span>
      </div>
      {info?.is_signed && <div className="warn">{t("signedWarning")}</div>}
      {info && <DocumentView key={info.doc_id} ref={view} info={info} />}
    </div>
  );
}
