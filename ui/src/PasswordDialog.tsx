import { useState } from "react";
import { ErrorCode, RpcError } from "./rpc/client";
import { t } from "./i18n";

export type AskPassword = (name: string, wrong: boolean) => Promise<string | null>;

/** Run ``open`` and, while the core says the file needs a password, ask for one and
 * try again. Null when the user gave up. The password is not kept anywhere here. */
export async function withPassword<T>(name: string, open: (password?: string) => Promise<T>,
                                      ask: AskPassword): Promise<T | null> {
  let password: string | undefined;
  for (;;) {
    try {
      return await open(password);
    } catch (e) {
      if (!(e instanceof RpcError && e.code === ErrorCode.NEEDS_PASSWORD)) throw e;
      const wrong = Boolean((e.data as { wrong?: boolean } | undefined)?.wrong);
      const next = await ask(name, wrong);
      if (next === null) return null;
      password = next;
    }
  }
}

export interface PasswordRequest { name: string; wrong: boolean; resolve: (password: string | null) => void }

/** Asks for the password of a PDF that needs one to open. */
export function PasswordDialog({ request }: { request: PasswordRequest }) {
  const [value, setValue] = useState("");
  const done = (v: string | null) => request.resolve(v);
  return (
    <div className="password-backdrop" onClick={(e) => e.stopPropagation()}>
      <form className="edit-popover password-dialog" role="dialog" aria-label={t("passwordTitle")}
        onSubmit={(e) => { e.preventDefault(); if (value) done(value); }}
        onKeyDown={(e) => { if (e.key === "Escape") done(null); }}>
        <strong>{t("passwordTitle")}</strong>
        <div>{t("passwordPrompt", { name: request.name })}</div>
        {request.wrong && <div className="row small status conflict">{t("passwordWrong")}</div>}
        <div className="row">
          <input type="password" value={value} onChange={(e) => setValue(e.target.value)} autoFocus
            aria-label={t("passwordLabel")} placeholder={t("passwordLabel")} autoComplete="off" />
        </div>
        <div className="row small muted">{t("passwordNote")}</div>
        <div className="row">
          <span className="spacer" />
          <button type="button" onClick={() => done(null)}>{t("cancel")}</button>
          <button type="submit" className="primary" disabled={!value}>{t("passwordOpen")}</button>
        </div>
      </form>
    </div>
  );
}
