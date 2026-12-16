import {
  checkBackend,
  getEvaluation,
  LanternApiError,
  submitEvaluationEvent,
  type ExtensionSettings,
  type RecentEvaluation,
  type ScorerResult,
} from "./client.js";
import { loadSettings, saveSettings } from "./storage.js";
import { activeWorkspace } from "./workspace.js";
import { requestBackendPermission } from "./permissions.js";

const DEFAULT_API_URL = "http://127.0.0.1:8000";
const $ = <T extends HTMLElement>(id: string): T => {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing popup element: ${id}`);
  return element as T;
};

const fields = {
  apiUrl: $("api-url") as HTMLInputElement,
  projectId: $("project-id") as HTMLInputElement,
  modelName: $("model-name") as HTMLInputElement,
  modelVersion: $("model-version") as HTMLInputElement,
  input: $("input-text") as HTMLTextAreaElement,
  output: $("output-text") as HTMLTextAreaElement,
  context: $("context-text") as HTMLTextAreaElement,
  confirm: $("confirm-submit") as HTMLInputElement,
};

let currentSettings: ExtensionSettings = {
  apiBaseUrl: DEFAULT_API_URL,
  projectId: "",
  sessionId: "",
  modelName: "",
  modelVersion: "",
};

function showMessage(message: string, error = false): void {
  const status = $("submission-status");
  status.textContent = message;
  status.classList.toggle("error", error);
}

function settingsFromForm(): ExtensionSettings {
  return {
    apiBaseUrl: fields.apiUrl.value.trim(),
    projectId: fields.projectId.value.trim(),
    sessionId: currentSettings.sessionId,
    modelName: fields.modelName.value.trim(),
    modelVersion: fields.modelVersion.value.trim(),
  };
}

async function persistSettings(): Promise<void> {
  currentSettings = settingsFromForm();
  await saveSettings(currentSettings);
}

function updatePreview(): void {
  const contentLength =
    fields.input.value.length + fields.output.value.length + fields.context.value.length;
  $("preview-text").textContent = contentLength
    ? `${fields.input.value.length} input chars · ${fields.output.value.length} response chars · ${fields.context.value.length} context chars. Only these fields and the configured project/model metadata will be submitted.`
    : "Nothing will be sent until you review and confirm.";
  $("submit").toggleAttribute(
    "disabled",
    !fields.confirm.checked ||
      !fields.input.value.trim() ||
      !fields.output.value.trim(),
  );
}

function renderScorers(scorers: ScorerResult[]): void {
  const list = $("scorer-results");
  list.replaceChildren();
  for (const scorer of scorers) {
    const item = document.createElement("li");
    item.className = "score-item";
    const top = document.createElement("div");
    top.className = "score-top";
    const name = document.createElement("span");
    name.className = "score-name";
    name.textContent = `${scorer.scorer_name} · ${scorer.scorer_version}`;
    const value = document.createElement("span");
    value.className = scorer.status === "scored" ? "score-value" : "status";
    value.textContent =
      scorer.status === "scored" && scorer.score !== null
        ? `${scorer.score} ${scorer.unit}`
        : `${scorer.status}${scorer.error_state ? ` · ${scorer.error_state}` : ""}`;
    const explanation = document.createElement("p");
    explanation.className = "score-explanation";
    explanation.textContent = scorer.explanation;
    top.append(name, value);
    item.append(top, explanation);
    list.append(item);
  }
}

function renderResult(
  runId: string,
  status: string,
  scorers: ScorerResult[],
): void {
  $("result").removeAttribute("hidden");
  $("run-status").textContent = status;
  $("run-status").className = `status ${status === "completed" ? "ok" : "error"}`;
  $("run-id").textContent = `Run ${runId}`;
  renderScorers(scorers);
}

async function readHistory(): Promise<RecentEvaluation[]> {
  const stored = await chrome.storage.local.get("lanternHistory");
  return Array.isArray(stored.lanternHistory)
    ? (stored.lanternHistory as RecentEvaluation[]).slice(0, 5)
    : [];
}

async function renderHistory(): Promise<void> {
  const list = $("history-list");
  list.replaceChildren();
  const entries = await readHistory();
  if (!entries.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "No submitted evaluations in this browser yet.";
    list.append(empty);
    return;
  }
  for (const entry of entries) {
    const item = document.createElement("li");
    item.className = "history-item";
    const run = document.createElement("span");
    run.className = "mono";
    run.textContent = entry.runId;
    const state = document.createElement("span");
    state.textContent = `${entry.status} · ${new Date(entry.completedAt).toLocaleString()}`;
    item.append(run, state);
    list.append(item);
  }
}

async function saveHistory(entry: RecentEvaluation): Promise<void> {
  const entries = await readHistory();
  const history = [entry, ...entries.filter((item) => item.runId !== entry.runId)].slice(0, 5);
  await chrome.storage.local.set({ lanternHistory: history });
  await renderHistory();
}

async function detectSite(): Promise<void> {
  const siteStatus = $("site-status");
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const hostname = tab?.url ? new URL(tab.url).hostname : "";
    if (hostname === "chatgpt.com" || hostname.endsWith(".chatgpt.com")) {
      siteStatus.textContent =
        "ChatGPT tab: user-selected text is available. No conversation is read automatically.";
    } else if (hostname) {
      siteStatus.textContent =
        "Manual text entry is available on this site. No page content is read automatically.";
    } else {
      siteStatus.textContent =
        "This browser page cannot be accessed; use manual text entry below.";
    }
  } catch {
    siteStatus.textContent =
      "Current page is unavailable to the extension; use manual text entry below.";
  }
}

async function restoreSettings(): Promise<void> {
  const saved = await loadSettings();
  fields.apiUrl.value = saved?.apiBaseUrl ?? DEFAULT_API_URL;
  fields.projectId.value = "";
  fields.modelName.value = saved?.modelName ?? "";
  fields.modelVersion.value = saved?.modelVersion ?? "";
  currentSettings = settingsFromForm();
}

function showApiError(error: unknown): string {
  if (error instanceof LanternApiError) {
    return `${error.message} (${error.code})`;
  }
  return error instanceof Error ? error.message : "Unexpected error.";
}

async function connect(): Promise<void> {
  const status = $("connection-status");
  try {
    if (!(await requestBackendPermission(fields.apiUrl.value.trim()))) {
      throw new Error("Permission to connect to this backend was not granted.");
    }
    await persistSettings();
    await checkBackend(currentSettings.apiBaseUrl);
    const workspace = await activeWorkspace(currentSettings.apiBaseUrl);
    currentSettings.projectId = workspace.projectId;
    currentSettings.sessionId = workspace.sessionId;
    fields.projectId.value = workspace.projectId;
    await saveSettings(currentSettings);
    status.textContent = "Connected";
    status.className = "status ok";
    showMessage("Backend health check succeeded.");
  } catch (error) {
    status.textContent = "Unavailable";
    status.className = "status error";
    showMessage(showApiError(error), true);
  }
}

async function useSelectedText(): Promise<void> {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.id === undefined) throw new Error("Active tab is unavailable.");
    const [selection] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => window.getSelection()?.toString() ?? "",
    });
    if (!selection?.result?.trim()) {
      showMessage("Select visible text on the page first, or enter the response manually.", true);
      return;
    }
    fields.output.value = selection.result;
    updatePreview();
    showMessage("Selected text added to the editable preview. Nothing has been submitted.");
  } catch {
    showMessage(
      "Could not read selected text on this page. You can still enter the response manually.",
      true,
    );
  }
}

async function submit(): Promise<void> {
  $("submit").setAttribute("disabled", "");
  showMessage("Submitting approved content to the configured backend…");
  try {
    if (!(await requestBackendPermission(fields.apiUrl.value.trim()))) {
      throw new Error("Permission to connect to this backend was not granted.");
    }
    await persistSettings();
    if (!currentSettings.sessionId) {
      const workspace = await activeWorkspace(currentSettings.apiBaseUrl);
      currentSettings.projectId = workspace.projectId;
      currentSettings.sessionId = workspace.sessionId;
      fields.projectId.value = workspace.projectId;
      await saveSettings(currentSettings);
    }
    const response = await submitEvaluationEvent(currentSettings, {
      inputText: fields.input.value,
      outputText: fields.output.value,
      contextText: fields.context.value,
    });
    const result = response.results[0];
    renderResult(
      response.evaluation_run.id,
      response.evaluation_run.status,
      result?.metrics?.scorers ?? [],
    );
    await saveHistory({
      runId: response.evaluation_run.id,
      eventId: response.event_id,
      status: response.evaluation_run.status,
      completedAt: new Date().toISOString(),
    });
    showMessage("Evaluation completed and persisted by LANTERN.");
  } catch (error) {
    showMessage(showApiError(error), true);
  } finally {
    updatePreview();
  }
}

async function openSidePanelWithAction(
  action: "ask" | "summarize_selection" | "explain_selection" | "summarize_page",
): Promise<void> {
  let selectedText = "";
  if (action === "summarize_selection" || action === "explain_selection") {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab?.id !== undefined) {
        const [selection] = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: () => window.getSelection()?.toString() ?? "",
        });
        selectedText = selection?.result?.trim() ?? "";
      }
    } catch {
      selectedText = "";
    }
  }
  await chrome.storage.session.set({
    lanternPopupAction: {
      action,
      selectedText,
      createdAt: new Date().toISOString(),
    },
  });
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.windowId === undefined) throw new Error("Active browser window is unavailable.");
  await chrome.sidePanel.open({ windowId: tab.windowId });
}

async function refreshRecentStatuses(): Promise<void> {
  if (!currentSettings.sessionId || !currentSettings.projectId) return;
  const history = await readHistory();
  let changed = false;
  for (const entry of history) {
    try {
      const evaluation = await getEvaluation(currentSettings, entry.runId);
      entry.status = evaluation.evaluation_run.status;
      changed = true;
    } catch {
      // Keep locally recorded history when the backend is offline or the session is unavailable.
    }
  }
  if (changed) {
    await chrome.storage.local.set({ lanternHistory: history });
    await renderHistory();
  }
}

async function initialize(): Promise<void> {
  await restoreSettings();
  fields.projectId.value = "";
  try {
    const workspace = await activeWorkspace(currentSettings.apiBaseUrl);
    currentSettings.projectId = workspace.projectId;
    currentSettings.sessionId = workspace.sessionId;
    fields.projectId.value = workspace.projectId;
  } catch {
    // The user can select and connect a backend when the local default is unavailable.
  }
  await renderHistory();
  await detectSite();
  updatePreview();
  $("connect").addEventListener("click", () => void connect());
  $("open-side-panel").addEventListener("click", async () => {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab?.windowId === undefined) throw new Error("Active browser window is unavailable.");
      await chrome.sidePanel.open({ windowId: tab.windowId });
    } catch (error) {
      showMessage(
        error instanceof Error ? error.message : "Could not open the LANTERN workspace.",
        true,
      );
    }
  });
  for (const [id, action] of [
    ["quick-ask", "ask"],
    ["quick-summarize-selection", "summarize_selection"],
    ["quick-explain-selection", "explain_selection"],
    ["quick-summarize-page", "summarize_page"],
  ] as const) {
    $(id).addEventListener("click", () => {
      void openSidePanelWithAction(action).catch((error) => {
        showMessage(
          error instanceof Error ? error.message : "Could not open LANTERN quick actions.",
          true,
        );
      });
    });
  }
  $("use-selection").addEventListener("click", () => void useSelectedText());
  $("submit").addEventListener("click", () => void submit());
  $("confirm-submit").addEventListener("change", updatePreview);
  for (const field of [fields.input, fields.output, fields.context]) {
    field.addEventListener("input", updatePreview);
  }
  $("clear-history").addEventListener("click", async () => {
    await chrome.storage.local.remove("lanternHistory");
    await renderHistory();
  });
  await refreshRecentStatuses();
}

void initialize();
