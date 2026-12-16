import test from "node:test";
import assert from "node:assert/strict";
import { LanternClient, LanternSdkError } from "../dist/index.js";

test("TypeScript SDK calls the session-scoped Library route", async () => {
  const calls = [];
  const fetcher = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith("/library")) {
      return new Response(
        JSON.stringify({
          id: "item-id",
          owner_user_id: null,
          project_id: "project-id",
          title: "Saved page",
          item_type: "webpage",
          content: "Page text",
          source_url: "https://example.test/page",
          tags: ["source"],
          metadata: {},
          archived: false,
          created_at: "2026-12-17T00:00:00Z",
          updated_at: "2026-12-17T00:00:00Z",
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return new Response(JSON.stringify({ configured: true, search_depths: ["basic", "advanced"], message: "ok" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  const client = new LanternClient({
    baseUrl: "http://127.0.0.1:8000",
    sessionId: "opaque-session",
    fetcher,
  });
  const item = await client.createKnowledgeItem("project-id", {
    title: "Saved page",
    itemType: "webpage",
    content: "Page text",
    sourceUrl: "https://example.test/page",
    tags: ["source"],
  });
  assert.equal(item.title, "Saved page");
  assert.equal(calls[0].init.headers["X-LANTERN-Session-ID"], "opaque-session");
  assert.equal(calls[0].init.headers.Authorization, undefined);
  assert.equal(calls[0].url, "http://127.0.0.1:8000/api/v1/anonymous/library");
  assert.equal(calls.length, 1);
});

test("SDK preserves structured API errors", async () => {
  const client = new LanternClient({
    baseUrl: "http://127.0.0.1:8000",
    sessionId: "opaque-session",
    fetcher: async () => new Response(
      JSON.stringify({ error: { code: "knowledge_item_not_found", message: "Not found." } }),
      { status: 404, headers: { "content-type": "application/json" } },
    ),
  });
  await assert.rejects(
    client.listKnowledgeItems("project-id"),
    (error) => error instanceof LanternSdkError &&
      error.status === 404 &&
      error.code === "knowledge_item_not_found",
  );
});
