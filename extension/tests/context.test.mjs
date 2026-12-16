import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const contextModuleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "context.js")).href
  : new URL("../dist/context.js", import.meta.url);
const {
  addContextSource,
  buildContextText,
  cleanPageText,
  createContextSource,
  removeContextSource,
} = await import(contextModuleUrl);

test("normalizes whitespace and removes repeated long lines", () => {
  const paragraph = "A repeated page paragraph containing enough text to exceed sixty characters.";
  assert.equal(
    cleanPageText(`${paragraph}\r\n\r\n${paragraph}\t  \r\nNext   line`, 500),
    `${paragraph}\n\nNext line`,
  );
});

test("truncates to the character budget without splitting surrogate pairs", () => {
  assert.equal(cleanPageText("abc😀def", 4), "abc…");
  assert.ok(cleanPageText("A long page with several useful sentences.", 16).length <= 16);
  assert.equal(cleanPageText("content", 1), "…");
});

test("supports an empty budget and rejects invalid limits", () => {
  assert.equal(cleanPageText("content", 0), "");
  assert.throws(() => cleanPageText("content", -1), RangeError);
  assert.throws(() => cleanPageText("content", 1.5), RangeError);
});

test("creates privacy-safe context sources and deduplicates canonical URLs", () => {
  const source = createContextSource(
    {
      title: "  Research page ",
      url: "https://example.test/article?private=value#section",
      selectedText: "Selected claim",
      pageText: "Full page text",
      tabId: 7,
    },
    "source-1",
    "2026-12-16T10:00:00.000Z",
  );
  assert.equal(source.url, "https://example.test/article");
  assert.equal(source.title, "Research page");
  assert.equal(source.tabId, 7);
  assert.match(source.content, /Selected claim/);
  assert.match(source.content, /Full page text/);
  assert.doesNotMatch(source.url, /private=value|section/);
  assert.deepEqual(addContextSource([], source), {
    sources: [source],
    status: "added",
  });
  assert.equal(addContextSource([source], { ...source, sourceId: "duplicate" }).status, "duplicate");
});

test("bounds source count, supports removal, and prepares bounded source-attributed context", () => {
  let sources = [];
  for (let index = 0; index < 5; index += 1) {
    const source = createContextSource(
      {
        title: `Page ${index}`,
        url: `https://example.test/${index}`,
        selectedText: "",
        pageText: "x".repeat(12_000),
      },
      `source-${index}`,
      "2026-12-16T10:00:00.000Z",
    );
    const added = addContextSource(sources, source);
    assert.equal(added.status, "added");
    sources = added.sources;
  }
  const extra = createContextSource(
    {
      title: "Extra",
      url: "https://example.test/extra",
      selectedText: "",
      pageText: "extra content",
    },
    "extra",
  );
  assert.equal(addContextSource(sources, extra).status, "limit");
  const context = buildContextText(sources, "Research notes", 8_000);
  assert.ok(context.length <= 8_000);
  assert.match(context, /\[Source 1\]/);
  assert.match(context, /Research notes/);
  assert.equal(removeContextSource(sources, "source-2").length, 4);
  assert.equal(removeContextSource(sources, "missing").length, 5);
});
