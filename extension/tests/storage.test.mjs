import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const storageUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "storage.js")).href
  : new URL("../dist/storage.js", import.meta.url);
const storage = await import(storageUrl);

function mockStorage() {
  const local = {};
  const session = {};
  globalThis.chrome = { storage: Object.fromEntries(["session", "local"].map((area) => [area, {
    get: async (key) => ({ [key]: (area === "local" ? local : session)[key] }),
    set: async (values) => Object.assign(area === "local" ? local : session, values),
    remove: async (key) => { delete (area === "local" ? local : session)[key]; },
  }])) };
  return { local, session };
}

test("legacy project API keys are discarded when settings migrate", async () => {
  const { local, session } = mockStorage();
  session.lanternAuthSession = { accessToken: "old-token", refreshToken: "old-refresh" };
  local.lanternSettings = { apiBaseUrl: "http://127.0.0.1:8000", projectId: "old-project",
    apiKey: "legacy-private-key", modelName: "", modelVersion: "" };
  const settings = await storage.loadSettings();
  assert.equal(settings.apiBaseUrl, "http://127.0.0.1:8000");
  assert.equal("apiKey" in settings, false);
  assert.equal("projectId" in settings, false);
  assert.equal("apiKey" in session.lanternSettings, false);
  assert.equal("lanternAuthSession" in session, false);
  assert.equal("lanternSettings" in local, false);
  delete globalThis.chrome;
});

test("anonymous workspace handle is persisted separately from settings", async () => {
  const { local, session } = mockStorage();
  const workspace = await storage.saveAnonymousWorkspace(
    { session_id: "opaque-session", project_id: "private-project" }, "https://api.example.test");
  assert.equal(workspace.sessionId, "opaque-session");
  assert.equal(local.lanternAnonymousWorkspace.sessionId, "opaque-session");
  await storage.saveSettings({ apiBaseUrl: "https://api.example.test", sessionId: "opaque-session",
    projectId: "private-project", modelName: "", modelVersion: "" });
  assert.equal("sessionId" in session.lanternSettings, false);
  assert.equal("projectId" in session.lanternSettings, false);
  delete globalThis.chrome;
});

test("evaluation history remains local, bounded, and clearable", async () => {
  mockStorage();
  for (let index = 0; index < 12; index += 1) {
    await storage.saveHistoryEntry({ runId: `run-${index}`, eventId: `event-${index}`,
      status: "completed", completedAt: new Date(0).toISOString() });
  }
  const history = await storage.loadHistory();
  assert.equal(history.length, 10);
  assert.equal(history[0].runId, "run-11");
  await storage.clearHistory();
  assert.deepEqual(await storage.loadHistory(), []);
  delete globalThis.chrome;
});
