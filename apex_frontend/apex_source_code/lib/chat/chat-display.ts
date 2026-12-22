/**
 * Prepare assistant message text for display: strip legacy ReAct trace,
 * extract [SOURCE:...] into a footnote list, fix mashed markdown.
 */

const SOURCE_TAG = /\[SOURCE:([^\]]+)\]/g;

export function extractSourcesFromBody(markdown: string): { body: string; sources: string[] } {
  const sources: string[] = [];
  const seen = new Set<string>();
  const body = markdown.replace(SOURCE_TAG, (_, inner: string) => {
    const s = String(inner).trim();
    if (s && !seen.has(s)) {
      seen.add(s);
      sources.push(s);
    }
    return "";
  });
  return { body: body.replace(/\n{3,}/g, "\n\n").trim(), sources };
}

/** Remove <thought>...</thought> and <think>...</think> tags emitted by reasoning models */
export function stripThoughtTags(text: string): string {
  return text
    .replace(/<(?:thought|think)>[\s\S]*?<\/(?:thought|think)>/gi, "")
    .trim();
}

/** Remove Thought/Action/Observation preamble when the model inlined the full trace */
export function stripReactPreamble(text: string): string {
  let t = stripThoughtTags(text);
  const fa = /\bFinal Answer:\s*([\s\S]+)$/i.exec(t);
  if (fa) {
    return fa[1].trim();
  }
  if (t.startsWith("Thought:")) {
    t = t.replace(
      /^Thought:\s*[\s\S]*?^Action:\s*[\s\S]*?^Observation:\s*[\s\S]*?(?=\[SOURCE:|\n##\s|##\s)/m,
      ""
    );
  }
  return t.trim();
}

export function fixMashedMarkdown(text: string): string {
  return text
    .replace(/\]\s*##\s*/g, "]\n\n## ")
    .replace(/\]\s*###\s*/g, "]\n\n### ");
}

/** Remove [EXCEL_GENERATED] lines from markdown — downloads are shown via message.artifacts */
export function stripExcelGeneratedMarkers(text: string): string {
  return text
    .replace(/\[EXCEL_GENERATED\][^\n]*/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** Run `transform` only on text outside ``` fenced blocks (do not mutate code). */
function applyOutsideCodeBlocks(markdown: string, transform: (chunk: string) => string): string {
  const parts = markdown.split(/(```[\s\S]*?```)/g);
  for (let i = 0; i < parts.length; i += 2) {
    parts[i] = transform(parts[i]);
  }
  return parts.join("");
}

/**
 * LLMs often emit broken list/markdown: a comma, parenthesis, or semicolon alone on the next line,
 * or a separate bullet that is only `,` / `)`. That parses as many tiny list items so commas and
 * `)` look "stranded" on their own lines — not fixable by CSS alone.
 */
export function mergeLlmFragmentedMarkdownLines(text: string): string {
  const lines = text.split("\n");
  const out: string[] = [];

  for (const line of lines) {
    const trimmed = line.trim();

    if (out.length === 0) {
      out.push(line);
      continue;
    }

    // Whole line is only a comma / semicolon / colon — glue to previous line
    if (/^[,;:]$/.test(trimmed)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + trimmed + " ";
      continue;
    }

    // Whole line is only '(' or ')' — glue to previous (common bad parenthetical splits)
    if (/^\($/.test(trimmed)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + " (";
      continue;
    }
    if (/^\)$/.test(trimmed)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + ")";
      continue;
    }

    // Bullet line that is only punctuation (e.g. "- ," or "- )")
    if (/^\s*[-*+]\s*,\s*$/.test(line)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + ",";
      continue;
    }
    if (/^\s*[-*+]\s*;\s*$/.test(line)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + "; ";
      continue;
    }
    if (/^\s*[-*+]\s*\)\s*$/.test(line)) {
      out[out.length - 1] = out[out.length - 1].replace(/\s*$/, "") + ")";
      continue;
    }

    out.push(line);
  }

  return out.join("\n");
}

/**
 * Valid markdown requires indented "continuation" lines inside a list. Models often omit the
 * indent, so the next line becomes a new paragraph or stray bullet — looks broken in the UI.
 * If the previous line is a list item and the current line is clearly not a new list/heading/table
 * row, merge it onto the list line (ChatGPT-style reflow, no extra npm packages).
 */
export function mergeUnindentedListContinuations(text: string): string {
  const lines = text.split("\n");
  const out: string[] = [];

  const isNewListOrHeadingOrFence = (line: string): boolean => {
    const t = line.trimStart();
    return (
      /^#{1,6}\s/.test(t) ||
      /^>\s/.test(t) ||
      /^```/.test(t) ||
      /^\|.+\|/.test(t) ||
      /^\s*[-*+]\s+\S/.test(line) ||
      /^\s*\d+\.\s+\S/.test(line)
    );
  };

  const looksLikeContinuation = (line: string, previousLine: string): boolean => {
    const t = line.trim();
    if (t.length === 0) return false;
    if (isNewListOrHeadingOrFence(line)) return false;

    const prevTrim = previousLine.trimEnd();
    // Strong signal: list item ended mid-parenthesis or with a dangling comma
    if (/\(\s*$/.test(prevTrim)) return true;
    if (/[,;:]\s*$/.test(prevTrim) && t.length < 160) return true;
    // Inline code / punctuation / lowercase glue (typical wrapped fragments)
    if (/^[`(,\[\]]/.test(t)) return true;
    if (/^[a-z]/.test(t) && t.length < 220) return true;
    if (/^[,;:\)\]\}\'\"]{1,4}$/.test(t)) return true;
    return false;
  };

  const previousIsListItem = (line: string): boolean =>
    /^\s*[-*+]\s+\S/.test(line) || /^\s*\d+\.\s+\S/.test(line);

  for (const line of lines) {
    // Blank line ends a block in CommonMark — never merge across it
    if (line.trim() === "") {
      out.push(line);
      continue;
    }
    if (out.length === 0) {
      out.push(line);
      continue;
    }
    const prev = out[out.length - 1];
    if (prev.trim() === "") {
      out.push(line);
      continue;
    }
    if (previousIsListItem(prev) && looksLikeContinuation(line, prev)) {
      out[out.length - 1] = prev.trimEnd() + " " + line.trimStart();
      continue;
    }
    out.push(line);
  }

  return out.join("\n");
}

function normalizeAssistantMarkdownChunk(chunk: string): string {
  let t = mergeLlmFragmentedMarkdownLines(chunk);
  for (let i = 0; i < 5; i++) {
    const next = mergeUnindentedListContinuations(t);
    if (next === t) break;
    t = next;
  }
  return t;
}

/**
 * Full pipeline for assistant bubble markdown + optional sources list.
 */
export function prepareAssistantDisplay(raw: string): { body: string; sources: string[] } {
  let t = stripReactPreamble(raw);
  t = fixMashedMarkdown(t);
  const { body, sources } = extractSourcesFromBody(t);
  let cleaned = stripExcelGeneratedMarkers(body);
  cleaned = applyOutsideCodeBlocks(cleaned, normalizeAssistantMarkdownChunk);
  return { body: cleaned, sources };
}

/** Trailing line added by WelcomeScreen when sending uploads: `\n[Attached: a.png, b.pdf]` */
const USER_ATTACHED_SUFFIX = /\n\[Attached: (.+?)\]$/;

/**
 * Split user bubble content into visible text and attachment filenames.
 * Prefer `attachmentNamesFromProps` when present (from upload metadata).
 */
export function parseUserMessageAttachment(
  content: string,
  attachmentNamesFromProps?: string[]
): { text: string; attachmentNames: string[] } {
  const suffixMatch = USER_ATTACHED_SUFFIX.exec(content);
  let text: string;
  let namesFromSuffix: string[] = [];

  if (suffixMatch && suffixMatch.index !== undefined) {
    text = content.slice(0, suffixMatch.index).trimEnd();
    namesFromSuffix = suffixMatch[1]
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  } else {
    text = content.replace(/\[Attached:.*?\]/g, "").trim();
  }

  const attachmentNames =
    attachmentNamesFromProps && attachmentNamesFromProps.length > 0
      ? attachmentNamesFromProps
      : namesFromSuffix;

  return { text: text.trim(), attachmentNames };
}
