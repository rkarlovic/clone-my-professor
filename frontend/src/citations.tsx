// Render an answer's [n] markers as references to its sources (rule 1: every answer cites),
// and the little Markdown models write (**bold**, *italics*, `code`) as formatting.

import { Fragment, type ReactNode } from "react";
import type { Citation } from "./api";

// One marker or several in a row: [1], [1, 2], [2][4], [2] [4].
const NUMS = String.raw`\[\d+(?:\s*[,;]\s*\d+)*\]`;
const MARKER = new RegExp(`${NUMS}(?:\\s*${NUMS})*`, "g");
// Inline formatting; never across lines. A single * needs a non-space after it, so a lone
// asterisk (2 * 3) stays text.
const FORMAT = /\*\*([^*\n]+?)\*\*|`([^`\n]+)`|\*([^*\s\n][^*\n]*?)\*/g;

export function citationLabel(c: Citation): string {
  return c.pages.length === 0 ? c.file_name : `${c.file_name}, str. ${c.pages.join(", ")}`;
}

export const sourceId = (prefix: string, n: number) => `src-${prefix}-${n}`;

/** Answer text with formatting applied and [1] / [1, 2] / [2][4] markers turned into one
 * superscript group of buttons that scroll to the source (buttons, not #anchors: the app uses
 * hash routes). Markers that name no cited source are left out, like the backend's citation
 * check. Text is never parsed as HTML. */
export function withCitations(text: string, citations: Citation[], prefix: string): ReactNode[] {
  const known = new Set(citations.map((c) => c.n));
  const markers = (part: string, key: string): ReactNode[] => {
    const out: ReactNode[] = [];
    let last = 0;
    for (const m of part.matchAll(MARKER)) {
      const at = m.index ?? 0;
      out.push(part.slice(last, at));
      const ns = [...new Set((m[0].match(/\d+/g) ?? []).map(Number))].filter((n) => known.has(n));
      if (ns.length > 0) {
        out.push(
          <sup key={`${key}m${at}`} className="cite">
            {ns.map((n, i) => (
              <Fragment key={n}>
                {i > 0 && ","}
                <button
                  type="button"
                  className="cite-link"
                  aria-label={`izvor ${n}`}
                  onClick={() => document.getElementById(sourceId(prefix, n))?.scrollIntoView()}
                >
                  {n}
                </button>
              </Fragment>
            ))}
          </sup>,
        );
      }
      last = at + m[0].length;
    }
    out.push(part.slice(last));
    return out;
  };

  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(FORMAT)) {
    const at = m.index ?? 0;
    out.push(...markers(text.slice(last, at), `t${last}`));
    if (m[1] !== undefined) out.push(<strong key={`b${at}`}>{markers(m[1], `b${at}`)}</strong>);
    else if (m[2] !== undefined) out.push(<code key={`c${at}`}>{m[2]}</code>);
    else out.push(<em key={`i${at}`}>{markers(m[3], `i${at}`)}</em>);
    last = at + m[0].length;
  }
  out.push(...markers(text.slice(last), `t${last}`));
  return out;
}
