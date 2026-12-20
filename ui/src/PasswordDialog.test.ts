import { describe, expect, it } from "vitest";
import { withPassword } from "./PasswordDialog";
import { ErrorCode, RpcError } from "./rpc/client";

const locked = (wrong: boolean) => new RpcError(ErrorCode.NEEDS_PASSWORD, "password", { name: "a.pdf", wrong });

describe("withPassword", () => {
  it("asks until the password is right", async () => {
    const asked: boolean[] = [];
    const tries: (string | undefined)[] = [];
    const r = await withPassword("a.pdf", async (pw) => {
      tries.push(pw);
      if (pw === "right") return "opened";
      throw locked(pw !== undefined);
    }, async (_name, wrong) => { asked.push(wrong); return asked.length === 1 ? "nope" : "right"; });
    expect(r).toBe("opened");
    expect(tries).toEqual([undefined, "nope", "right"]);
    expect(asked).toEqual([false, true]);
  });

  it("gives up when the user cancels, and passes other errors on", async () => {
    expect(await withPassword("a.pdf", async () => { throw locked(false); }, async () => null)).toBeNull();
    await expect(withPassword("a.pdf", async () => { throw new RpcError(ErrorCode.NOT_FOUND, "gone"); },
                              async () => "x")).rejects.toThrow("gone");
  });
});
