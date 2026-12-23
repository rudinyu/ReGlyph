import { expect, test } from "vitest";
import app from "./App.tsx?raw";

// Two parts of the workspace with the same key: React left the closed document
// on the page, beside the one opened after it.
test("only the document's view is keyed by the document alone", () => {
  expect(app.match(/<\w+ key=\{info\.doc_id\}/g)).toEqual(["<DocumentView key={info.doc_id}"]);
});
