/**
 * A PDF's text as it reads on the page. Some fonts call their hyphen U+00AD
 * (soft hyphen), which the page shows and a web view hides: the minus sign of
 * an amount would be missing. One character for one, so offsets stay the same.
 */
export const shownText = (text: string): string => text.replace(/\u00ad/g, "-");
