import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const permissionsModuleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "permissions.js")).href
  : new URL("../dist/permissions.js", import.meta.url);
const { requestBackendPermission } = await import(permissionsModuleUrl);
const manifest = JSON.parse(
  await readFile(new URL("../manifest.json", import.meta.url), "utf8"),
);

test("tab and page access remain optional until the user chooses tabs", () => {
  assert.equal(manifest.permissions.includes("tabs"), false);
  assert.ok(manifest.optional_permissions.includes("tabs"));
  assert.deepEqual(manifest.optional_host_permissions, ["http://*/*", "https://*/*"]);
});

test("localhost backend uses only the manifest's local host permissions", async () => {
  let permissionRequests = 0;
  globalThis.chrome = {
    permissions: {
      request: async () => {
        permissionRequests += 1;
        return true;
      },
    },
  };
  assert.equal(await requestBackendPermission("http://127.0.0.1:8000"), true);
  assert.equal(await requestBackendPermission("http://localhost:9000"), true);
  assert.equal(permissionRequests, 0);
  delete globalThis.chrome;
});

test("remote HTTPS access is requested for only the configured origin", async () => {
  let requested;
  globalThis.chrome = {
    permissions: {
      request: async (permissions) => {
        requested = permissions;
        return true;
      },
    },
  };
  assert.equal(await requestBackendPermission("https://lantern.example:8443/api"), true);
  assert.deepEqual(requested, { origins: ["https://lantern.example:8443/*"] });
  delete globalThis.chrome;
});

test("insecure remote and credential-bearing backend URLs are rejected", async () => {
  globalThis.chrome = {
    permissions: {
      request: async () => {
        throw new Error("Permission prompt should not be reached.");
      },
    },
  };
  await assert.rejects(
    requestBackendPermission("http://lantern.example"),
    /HTTPS is required/,
  );
  await assert.rejects(
    requestBackendPermission("https://user:pass@lantern.example"),
    /embedded credentials/,
  );
  delete globalThis.chrome;
});
