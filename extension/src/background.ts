import { cleanPageText, type CapturedPage } from "./context.js";

const PANEL_PATH = "sidepanel.html";

async function configureSidePanel(): Promise<void> {
  await chrome.sidePanel.setOptions({ path: PANEL_PATH, enabled: true });
  await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false });
}

chrome.runtime.onInstalled.addListener(() => {
  void configureSidePanel().catch((error: unknown) => {
    console.error("Could not configure the LANTERN side panel.", error);
  });
});

chrome.runtime.onStartup.addListener(() => {
  void configureSidePanel().catch((error: unknown) => {
    console.error("Could not restore the LANTERN side panel.", error);
  });
});

interface CaptureRequest {
  type: "LANTERN_CAPTURE_ACTIVE_PAGE";
}

interface CaptureSelectedTabsRequest {
  type: "LANTERN_CAPTURE_SELECTED_TABS";
  tabIds: number[];
}

interface CapturedTabResult {
  tabId: number;
  ok: boolean;
  page?: CapturedPage;
  error?: string;
}

function isCaptureRequest(message: unknown): message is CaptureRequest {
  return (
    typeof message === "object" &&
    message !== null &&
    Object.keys(message).length === 1 &&
    "type" in message &&
    message.type === "LANTERN_CAPTURE_ACTIVE_PAGE"
  );
}

function isCaptureSelectedTabsRequest(
  message: unknown,
): message is CaptureSelectedTabsRequest {
  if (typeof message !== "object" || message === null) return false;
  const request = message as Record<string, unknown>;
  return (
    Object.keys(request).length === 2 &&
    request.type === "LANTERN_CAPTURE_SELECTED_TABS" &&
    Array.isArray(request.tabIds) &&
    request.tabIds.length > 0 &&
    request.tabIds.length <= 5 &&
    request.tabIds.every((tabId) => Number.isSafeInteger(tabId) && tabId > 0) &&
    new Set(request.tabIds).size === request.tabIds.length
  );
}

chrome.runtime.onMessage.addListener((message: unknown, sender, sendResponse) => {
  if (
    sender.id !== chrome.runtime.id ||
    sender.url !== chrome.runtime.getURL(PANEL_PATH)
  ) {
    return;
  }

  const capture = isCaptureRequest(message)
    ? captureActivePage().then((page) => ({ ok: true, page }))
    : isCaptureSelectedTabsRequest(message)
      ? captureSelectedTabs(message.tabIds).then((pages) => ({ ok: true, pages }))
      : undefined;
  if (!capture) return;

  const error = isCaptureRequest(message)
    ? "This page cannot be read. You can enter the context manually."
    : "Selected page content could not be read. You can enter context manually.";
  void capture.then(sendResponse).catch(() => sendResponse({ ok: false, error }));
  return true;
});

async function captureActivePage(): Promise<CapturedPage> {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (tab?.id === undefined || !tab.url) throw new Error("No active page is available.");
  return captureTab(tab.id, tab.url);
}

async function captureSelectedTabs(tabIds: number[]): Promise<CapturedTabResult[]> {
  const tabs = await chrome.tabs.query({ currentWindow: true });
  const results: CapturedTabResult[] = [];
  for (const tabId of tabIds) {
    const tab = tabs.find((candidate) => candidate.id === tabId);
    if (!tab?.url) {
      results.push({ tabId, ok: false, error: "Tab is no longer available." });
      continue;
    }
    try {
      results.push({ tabId, ok: true, page: await captureTab(tabId, tab.url) });
    } catch {
      results.push({
        tabId,
        ok: false,
        error: "This tab cannot be read. It may be restricted or permission was not granted.",
      });
    }
  }
  return results;
}

async function captureTab(tabId: number, tabUrl: string): Promise<CapturedPage> {
  const pageUrl = new URL(tabUrl);
  if (pageUrl.protocol !== "http:" && pageUrl.protocol !== "https:") {
    throw new Error("Browser-internal pages cannot be captured.");
  }
  const [result] = await chrome.scripting.executeScript({
    target: { tabId },
    func: extractReadablePage,
  });
  if (!result?.result) throw new Error("The page did not return readable content.");
  return {
    ...result.result,
    tabId,
    selectedText: cleanPageText(result.result.selectedText, 10_000),
    pageText: cleanPageText(result.result.pageText, 12_000),
  };
}

function extractReadablePage(): CapturedPage {
  const textOf = (element: Element | null): string =>
    element && "innerText" in element && typeof element.innerText === "string"
      ? element.innerText
      : "";
  const mainText = textOf(document.querySelector("main, [role=main]")).trim();
  let articleText = "";
  for (const article of Array.from(document.querySelectorAll("article"))) {
    const candidateText = textOf(article).trim();
    if (candidateText.length > articleText.length) articleText = candidateText;
  }
  const pageText =
    mainText.length >= 200
      ? mainText
      : articleText.length >= 200
        ? articleText
        : document.body?.innerText ?? "";
  return {
    title: document.title.slice(0, 500),
    url: `${location.origin}${location.pathname}`,
    selectedText: window.getSelection()?.toString().slice(0, 10_000) ?? "",
    pageText: pageText.slice(0, 60_000),
  };
}
