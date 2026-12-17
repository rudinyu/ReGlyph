import { ask as nativeAsk, message as nativeMessage } from "@tauri-apps/plugin-dialog";
import { t } from "./i18n";

interface Options { title: string; kind: "info" | "warning" | "error" }

// The system's own buttons would follow the system language, or stay English.
export const ask = (text: string, options: Options) =>
  nativeAsk(text, { ...options, okLabel: t("yes"), cancelLabel: t("no") });
export const message = (text: string, options: Options) => nativeMessage(text, { ...options, okLabel: t("ok") });
