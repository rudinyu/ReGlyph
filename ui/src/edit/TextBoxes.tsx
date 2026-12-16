import { memo, useEffect, useState } from "react";
import { call, type DocumentInfo } from "../rpc/client";
import type { TextObject } from "../rpc/protocol.gen";
import { userRectToCss } from "./geometry";

interface Props {
  info: DocumentInfo;
  page: number;
  rev: number; // edits change where the text is
  zoom: number;
}

/** A dashed box around every piece of text of a page, to show what a click
 *  selects. The boxes take no clicks themselves. */
export const TextBoxes = memo(function TextBoxes({ info, page, rev, zoom }: Props) {
  const [objects, setObjects] = useState<TextObject[]>([]);
  useEffect(() => {
    let current = true;
    call("edit.objects", { doc_id: info.doc_id, page })
      .then((r) => { if (current) setObjects(r.objects); })
      .catch(() => { if (current) setObjects([]); }); // only a help: the page works without it
    return () => { current = false; };
  }, [info.doc_id, page, rev]);
  return (
    <>{objects.map((o, i) => (
      <div key={i} className={o.editable ? "text-box" : "text-box locked"} style={userRectToCss(info, page, o.rect, zoom)} />
    ))}</>
  );
});
