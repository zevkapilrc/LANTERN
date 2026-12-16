import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const moduleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "client.js")).href
  : new URL("../dist/client.js", import.meta.url);
const api = await import(moduleUrl);
const settings = { apiBaseUrl: "http://127.0.0.1:8000", projectId: "project-id",
  sessionId: "opaque-session", modelName: "", modelVersion: "" };

test("anonymous session creation has no account or bearer credentials", async () => {
  let captured;
  const result = await api.createAnonymousWorkspace(settings.apiBaseUrl, async (url, init) => {
    captured = { url, init };
    return new Response(JSON.stringify({ session_id: settings.sessionId, project_id: settings.projectId }), { status: 201 });
  });
  assert.equal(captured.url.endsWith("/api/v1/anonymous/sessions"), true);
  assert.equal(captured.init.headers.Authorization, undefined);
  assert.equal(result.session_id, settings.sessionId);
});

test("evaluation submissions use the private anonymous session header", async () => {
  let captured;
  await api.submitEvaluationEvent(settings, { inputText: "question", outputText: "answer" }, async (url, init) => {
    captured = { url, init };
    return new Response(JSON.stringify({ event_id: "event", evaluation_run: { id: "run", status: "completed" }, results: [] }), { status: 201 });
  });
  assert.ok(captured.url.endsWith("/api/v1/anonymous/events"));
  assert.equal(captured.init.headers["X-LANTERN-Session-ID"], settings.sessionId);
  assert.equal(captured.init.headers.Authorization, undefined);
});

test("conversation create and list use the isolated anonymous workspace API", async () => {
  const calls = [];
  const fetcher = async (url, init = {}) => {
    calls.push({ url, init });
    const body = url.endsWith("/conversations")
      ? { id: "conversation", project_id: settings.projectId, title: "Test", created_at: "", updated_at: "" }
      : { items: [], total: 0, page: 1, page_size: 10, pages: 0 };
    return new Response(JSON.stringify(body), { status: 200 });
  };
  await api.createConversation(settings, settings.sessionId, "Test", fetcher);
  await api.listConversations(settings, settings.sessionId, 1, 10, fetcher);
  assert.match(calls[0].url, /\/api\/v1\/anonymous\/conversations$/);
  assert.equal(calls[0].init.headers["X-LANTERN-Session-ID"], settings.sessionId);
  assert.equal(calls[0].init.headers.Authorization, undefined);
  assert.match(calls[1].url, /page=1&page_size=10/);
});

test("assistant calls send the session handle and approved context", async () => {
  let captured;
  await api.generateConversationResponse(settings, settings.sessionId, "conversation", {
    message: "Summarize", taskType: "summarization", contextText: "Approved excerpt",
  }, async (url, init) => {
    captured = { url, init };
    return new Response(JSON.stringify({ user_message: {}, assistant_message: {}, provider: "groq", model: "test", usage: {} }), { status: 200 });
  });
  assert.match(captured.url, /\/api\/v1\/anonymous\/conversations\/conversation\/generate$/);
  assert.equal(captured.init.headers["X-LANTERN-Session-ID"], settings.sessionId);
  assert.equal(JSON.parse(captured.init.body).context_text, "Approved excerpt");
});

test("backend URLs reject non-HTTPS remote endpoints and embedded credentials", () => {
  assert.throws(() => api.apiUrl("http://api.example.test", "/health"), /HTTPS/);
  assert.throws(() => api.apiUrl("https://person:secret@example.test", "/health"), /credentials/);
});
