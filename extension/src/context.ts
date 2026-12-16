export interface CapturedPage {
  title: string;
  url: string;
  selectedText: string;
  pageText: string;
  tabId?: number;
}

export interface ContextSource {
  sourceId: string;
  sourceType: "page";
  tabId?: number;
  url: string;
  title: string;
  capturedAt: string;
  captureStatus: "captured";
  content: string;
}

export const MAX_CONTEXT_SOURCES = 5;
export const MAX_COMBINED_CONTEXT_CHARS = 60_000;

export function cleanPageText(text: string, maxChars: number): string {
  if (!Number.isInteger(maxChars) || maxChars < 0) {
    throw new RangeError("maxChars must be a non-negative integer.");
  }
  if (maxChars === 0) return "";

  const seen = new Set<string>();
  const lines: string[] = [];
  for (const rawLine of text
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "")
    .replace(/\r\n?/g, "\n")
    .replace(/\u00a0/g, " ")
    .split("\n")) {
    const line = rawLine.replace(/[\t ]+/g, " ").trim();
    if (!line) {
      if (lines.length > 0 && lines[lines.length - 1] !== "") lines.push("");
      continue;
    }

    const key = line.toLowerCase();
    if (line.length >= 60 && seen.has(key)) continue;
    if (line.length >= 60) seen.add(key);
    lines.push(line);
  }

  const cleaned = lines.join("\n").trim();
  if (cleaned.length <= maxChars) return cleaned;
  if (maxChars === 1) return "…";

  const contentLimit = maxChars - 1;
  let end = cleaned.lastIndexOf("\n", contentLimit - 1);
  if (end < contentLimit * 0.75) {
    end = cleaned.lastIndexOf(" ", contentLimit - 1);
  }
  if (end < contentLimit * 0.75) end = contentLimit;
  if (
    end > 0 &&
    cleaned.charCodeAt(end - 1) >= 0xd800 &&
    cleaned.charCodeAt(end - 1) <= 0xdbff
  ) {
    end -= 1;
  }
  return `${cleaned.slice(0, end).trimEnd()}…`;
}

export function createContextSource(
  page: CapturedPage,
  sourceId: string = crypto.randomUUID(),
  capturedAt = new Date().toISOString(),
): ContextSource {
  const parsed = new URL(page.url);
  if (
    (parsed.protocol !== "http:" && parsed.protocol !== "https:") ||
    parsed.username ||
    parsed.password
  ) {
    throw new Error("Context sources must use a safe HTTP(S) URL.");
  }
  const content = [
    page.selectedText.trim()
      ? `Selected text:\n${cleanPageText(page.selectedText, 10_000)}`
      : "",
    page.pageText.trim() ? `Page text:\n${cleanPageText(page.pageText, 12_000)}` : "",
  ]
    .filter(Boolean)
    .join("\n\n");
  if (!content) throw new Error("The selected page contained no readable content.");
  return {
    sourceId,
    sourceType: "page",
    ...(page.tabId === undefined ? {} : { tabId: page.tabId }),
    url: `${parsed.origin}${parsed.pathname}`,
    title: page.title.trim().slice(0, 500) || "Untitled page",
    capturedAt,
    captureStatus: "captured",
    content,
  };
}

export function addContextSource(
  sources: ContextSource[],
  source: ContextSource,
): { sources: ContextSource[]; status: "added" | "duplicate" | "limit" } {
  if (sources.some((item) => item.url === source.url)) {
    return { sources, status: "duplicate" };
  }
  if (sources.length >= MAX_CONTEXT_SOURCES) {
    return { sources, status: "limit" };
  }
  return { sources: [...sources, source], status: "added" };
}

export function removeContextSource(
  sources: ContextSource[],
  sourceId: string,
): ContextSource[] {
  return sources.filter((source) => source.sourceId !== sourceId);
}

export function buildContextText(
  sources: ContextSource[],
  notes: string,
  maxChars = MAX_COMBINED_CONTEXT_CHARS,
): string {
  if (!Number.isInteger(maxChars) || maxChars < 0) {
    throw new RangeError("maxChars must be a non-negative integer.");
  }
  if (maxChars === 0) return "";
  const cleanedNotes = cleanPageText(notes, Math.min(10_000, maxChars));
  if (!sources.length) return cleanedNotes;

  const remaining = Math.max(0, maxChars - cleanedNotes.length - 2);
  const perSourceBudget = Math.floor(remaining / sources.length);
  const blocks = sources.map((source, index) => {
    const header = [
      `[Source ${index + 1}]`,
      `Title: ${source.title}`,
      `URL: ${source.url}`,
      `Captured: ${source.capturedAt}`,
    ].join("\n");
    const contentBudget = Math.max(0, perSourceBudget - header.length - 1);
    return `${header}\n${cleanPageText(source.content, contentBudget)}`;
  });
  return cleanPageText(
    [cleanedNotes, ...blocks].filter(Boolean).join("\n\n"),
    maxChars,
  );
}
