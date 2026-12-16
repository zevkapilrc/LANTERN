import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const authModuleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "auth.js")).href
  : new URL("../dist/auth.js", import.meta.url);
const { activeAuthSession } = await import(authModuleUrl);

test("clears user tokens when the configured backend changes", async () => {
  const session = {
    lanternAuthSession: {
      apiBaseUrl: "http://127.0.0.1:8000",
      accessToken: "lnt_access_token",
      refreshToken: "lnt_refresh_token",
      expiresAt: Date.now() + 60_000,
      user: {
        id: "user-id",
        email: "person@example.test",
        display_name: "Person",
      },
    },
  };
  globalThis.chrome = {
    storage: {
      session: {
        get: async (key) => ({ [key]: session[key] }),
        remove: async (key) => { delete session[key]; },
      },
    },
  };

  await assert.rejects(
    activeAuthSession("http://127.0.0.1:8001"),
    /configured backend changed/,
  );
  assert.equal("lanternAuthSession" in session, false);
  delete globalThis.chrome;
});
