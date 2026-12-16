import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

function backgroundModuleUrl(suffix = "") {
  const url = process.env.LANTERN_TEST_DIST_DIR
    ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "background.js"))
    : new URL("../dist/background.js", import.meta.url);
  if (suffix) url.searchParams.set("test", suffix);
  return url.href;
}

test("background accepts capture messages only from its side panel and strips URL query", async () => {
  let messageListener;
  let installListener;
  let startupListener;
  let executedScript = false;
  const extensionId = "abcdefghijklmnopabcdefghijklmnop";

  globalThis.document = {
    title: "Example page",
    body: { innerText: "Readable page content" },
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  globalThis.location = {
    origin: "https://example.test",
    pathname: "/article",
  };
  globalThis.window = {
    getSelection: () => ({ toString: () => "Selected sentence" }),
  };
  globalThis.chrome = {
    runtime: {
      id: extensionId,
      getURL: (path) => `chrome-extension://${extensionId}/${path}`,
      onInstalled: { addListener: (listener) => { installListener = listener; } },
      onStartup: { addListener: (listener) => { startupListener = listener; } },
      onMessage: { addListener: (listener) => { messageListener = listener; } },
    },
    sidePanel: {
      setOptions: async () => {},
      setPanelBehavior: async () => {},
    },
    tabs: {
      query: async () => [{
        id: 8,
        url: "https://example.test/article?private=value#section",
      }],
    },
    scripting: {
      executeScript: async ({ func }) => {
        executedScript = true;
        return [{ result: func() }];
      },
    },
  };

  await import(backgroundModuleUrl("capture"));
  assert.equal(typeof installListener, "function");
  assert.equal(typeof startupListener, "function");

  let externalResponse;
  const rejected = messageListener(
    { type: "LANTERN_CAPTURE_ACTIVE_PAGE" },
    { id: "other-extension", url: "chrome-extension://other/panel.html" },
    (response) => { externalResponse = response; },
  );
  assert.equal(rejected, undefined);
  assert.equal(externalResponse, undefined);
  assert.equal(executedScript, false);

  const response = await new Promise((resolve) => {
    const keepChannelOpen = messageListener(
      { type: "LANTERN_CAPTURE_ACTIVE_PAGE" },
      { id: extensionId, url: `chrome-extension://${extensionId}/sidepanel.html` },
      resolve,
    );
    assert.equal(keepChannelOpen, true);
  });
  assert.equal(response.ok, true);
  assert.deepEqual(response.page, {
    title: "Example page",
    url: "https://example.test/article",
    selectedText: "Selected sentence",
    pageText: "Readable page content",
    tabId: 8,
  });
  assert.equal(executedScript, true);

  delete globalThis.chrome;
  delete globalThis.document;
  delete globalThis.location;
  delete globalThis.window;
});

test("background capture fails safely for browser-internal URLs", async () => {
  let messageListener;
  let scriptExecuted = false;
  const extensionId = "abcdefghijklmnopabcdefghijklmnop";
  globalThis.chrome = {
    runtime: {
      id: extensionId,
      getURL: (path) => `chrome-extension://${extensionId}/${path}`,
      onInstalled: { addListener: () => {} },
      onStartup: { addListener: () => {} },
      onMessage: { addListener: (listener) => { messageListener = listener; } },
    },
    sidePanel: {
      setOptions: async () => {},
      setPanelBehavior: async () => {},
    },
    tabs: { query: async () => [{ id: 2, url: "chrome://settings" }] },
    scripting: {
      executeScript: async () => {
        scriptExecuted = true;
        return [];
      },
    },
  };

  await import(backgroundModuleUrl("restricted-page"));
  const response = await new Promise((resolve) => {
    messageListener(
      { type: "LANTERN_CAPTURE_ACTIVE_PAGE" },
      { id: extensionId, url: `chrome-extension://${extensionId}/sidepanel.html` },
      resolve,
    );
  });
  assert.deepEqual(response, {
    ok: false,
    error: "This page cannot be read. You can enter the context manually.",
  });
  assert.equal(scriptExecuted, false);

  delete globalThis.chrome;
});

test("background captures only explicitly selected web tabs from its side panel", async () => {
  let messageListener;
  const executedTabIds = [];
  const extensionId = "abcdefghijklmnopabcdefghijklmnop";
  globalThis.document = {
    title: "Selected article",
    body: { innerText: "Selected page content" },
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  globalThis.location = {
    origin: "https://selected.example",
    pathname: "/source",
  };
  globalThis.window = {
    getSelection: () => ({ toString: () => "" }),
  };
  globalThis.chrome = {
    runtime: {
      id: extensionId,
      getURL: (path) => `chrome-extension://${extensionId}/${path}`,
      onInstalled: { addListener: () => {} },
      onStartup: { addListener: () => {} },
      onMessage: { addListener: (listener) => { messageListener = listener; } },
    },
    sidePanel: {
      setOptions: async () => {},
      setPanelBehavior: async () => {},
    },
    tabs: {
      query: async () => [
        { id: 2, url: "https://unselected.example/article" },
        { id: 3, url: "https://selected.example/source?private=value" },
      ],
    },
    scripting: {
      executeScript: async ({ target, func }) => {
        executedTabIds.push(target.tabId);
        return [{ result: func() }];
      },
    },
  };

  await import(backgroundModuleUrl("selected-tabs"));
  const sender = {
    id: extensionId,
    url: `chrome-extension://${extensionId}/sidepanel.html`,
  };
  const response = await new Promise((resolve) => {
    const keepChannelOpen = messageListener(
      { type: "LANTERN_CAPTURE_SELECTED_TABS", tabIds: [3] },
      sender,
      resolve,
    );
    assert.equal(keepChannelOpen, true);
  });
  assert.deepEqual(executedTabIds, [3]);
  assert.equal(response.ok, true);
  assert.equal(response.pages[0].page.url, "https://selected.example/source");

  const rejected = messageListener(
    { type: "LANTERN_CAPTURE_SELECTED_TABS", tabIds: [3, 3] },
    sender,
    () => {},
  );
  assert.equal(rejected, undefined);
  assert.deepEqual(executedTabIds, [3]);

  delete globalThis.chrome;
  delete globalThis.document;
  delete globalThis.location;
  delete globalThis.window;
});
