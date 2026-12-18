import { ask as nativeAsk, message as nativeMessage } from "@tauri-apps/plugin-dialog";
import { t } from "./i18n";

interface Options { title: string; kind?: "info" | "warning" | "error"; okLabel?: string; cancelLabel?: string }

// The system's own buttons would follow the system language, or stay English.
export const ask = (text: string, options: Options) =>
  nativeAsk(text, { okLabel: t("yes"), cancelLabel: t("no"), ...options });
export const message = (text: string, options: Options) => nativeMessage(text, { ...options, okLabel: t("ok") });
