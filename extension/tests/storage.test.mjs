import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const storageModuleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "storage.js")).href
  : new URL("../dist/storage.js", import.meta.url);
const {
  clearHistory,
  clearAuthSession,
  loadAuthSession,
  loadHistory,
  loadSettings,
  saveAuthTokens,
  saveHistoryEntry,
  saveSettings,
} = await import(storageModuleUrl);

test("settings are migrated from legacy local storage to session-only storage", async () => {
  const local = {
    lanternSettings: {
      apiBaseUrl: "http://127.0.0.1:8000",
      projectId: "project",
      apiKey: "lntr-legacy-secret",
      modelName: "",
      modelVersion: "",
    },
    lanternHistory: [],
  };
  const session = {};
  globalThis.chrome = {
    storage: {
      session: {
        get: async (key) => ({ [key]: session[key] }),
        set: async (values) => Object.assign(session, values),
        remove: async (key) => { delete session[key]; },
      },
      local: {
        get: async (key) => ({ [key]: local[key] }),
        set: async (values) => Object.assign(local, values),
        remove: async (key) => { delete local[key]; },
      },
    },
  };

  const settings = await loadSettings();
  assert.equal(settings.apiKey, "lntr-legacy-secret");
  assert.equal(session.lanternSettings.apiKey, "lntr-legacy-secret");
  assert.equal("lanternSettings" in local, false);

  await saveSettings({ ...settings, apiKey: "" });
  assert.equal(session.lanternSettings.apiKey, "");

  delete globalThis.chrome;
});

test("user tokens stay in session storage and can be cleared", async () => {
  const session = {};
  const local = {};
  globalThis.chrome = {
    storage: {
      session: {
        get: async (key) => ({ [key]: session[key] }),
        set: async (values) => Object.assign(session, values),
        remove: async (key) => { delete session[key]; },
      },
      local: {
        get: async (key) => ({ [key]: local[key] }),
        set: async (values) => Object.assign(local, values),
        remove: async (key) => { delete local[key]; },
      },
    },
  };
  const stored = await saveAuthTokens({
    access_token: "lnt_access_token",
    refresh_token: "lnt_refresh_token",
    token_type: "Bearer",
    expires_in: 900,
    user: {
      id: "user-id",
      email: "person@example.test",
      display_name: "Person",
    },
  }, "http://127.0.0.1:8000");
  assert.equal((await loadAuthSession()).accessToken, "lnt_access_token");
  assert.equal(stored.apiBaseUrl, "http://127.0.0.1:8000");
  assert.ok(stored.expiresAt > Date.now());
  assert.equal("lanternAuthSession" in local, false);

  await clearAuthSession();
  assert.equal(await loadAuthSession(), undefined);
  delete globalThis.chrome;
});

test("evaluation history remains local, bounded, and clearable", async () => {
  const local = {};
  const session = {};
  globalThis.chrome = {
    storage: {
      session: {
        get: async (key) => ({ [key]: session[key] }),
        set: async (values) => Object.assign(session, values),
      },
      local: {
        get: async (key) => ({ [key]: local[key] }),
        set: async (values) => Object.assign(local, values),
        remove: async (key) => { delete local[key]; },
      },
    },
  };

  for (let index = 0; index < 12; index += 1) {
    await saveHistoryEntry({
      runId: `run-${index}`,
      eventId: `event-${index}`,
      status: "completed",
      completedAt: new Date(0).toISOString(),
    });
  }
  const history = await loadHistory();
  assert.equal(history.length, 10);
  assert.equal(history[0].runId, "run-11");
  assert.equal("lanternHistory" in session, false);

  await clearHistory();
  assert.deepEqual(await loadHistory(), []);
  delete globalThis.chrome;
});
