import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const moduleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "client.js")).href
  : new URL("../dist/client.js", import.meta.url);
const { createAnonymousWorkspace } = await import(moduleUrl);

test("creates a browser workspace without account credentials", async () => {
  let request;
  const workspace = await createAnonymousWorkspace("http://127.0.0.1:8000", async (url, init) => {
    request = { url, init };
    return new Response(JSON.stringify({ session_id: "session-id", project_id: "project-id" }), { status: 201 });
  });
  assert.equal(request.url, "http://127.0.0.1:8000/api/v1/anonymous/sessions");
  assert.equal(request.init.headers.Authorization, undefined);
  assert.deepEqual(workspace, { session_id: "session-id", project_id: "project-id" });
});

test("Edge manifest requests no identity permission", async () => {
  const manifest = JSON.parse(await readFile(new URL("../manifest.json", import.meta.url), "utf8"));
  assert.equal(manifest.permissions.includes("identity"), false);
});
