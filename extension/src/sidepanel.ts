import {
  appendConversationMessage,
  checkBackend,
  createConversation,
  deleteConversation,
  generateConversationResponse,
  getEvaluation,
  getAssistantCapabilities,
  LanternApiError,
  listConversationMessages,
  listConversations,
  listOwnedProjects,
  submitEvaluationEvent,
  streamConversationResponse,
  type ConversationMessage,
  type ConversationRecord,
  type ContextSourceReference,
  type AssistantContextSource,
  type AssistantProviderStatus,
  type AssistantTaskType,
  type ExtensionSettings,
  type RecentEvaluation,
  type ScorerResult,
} from "./client.js";
import {
  addContextSource,
  buildContextText,
  createContextSource,
  cleanPageText,
  MAX_CONTEXT_SOURCES,
  removeContextSource,
  type CapturedPage,
  type ContextSource,
} from "./context.js";
import {
  activeAuthSession,
  signIn as startUserSignIn,
  signOut as endUserSignIn,
} from "./auth.js";
import {
  clearHistory,
  loadHistory,
  loadSettings,
  saveHistoryEntry,
  saveSettings,
} from "./storage.js";
import type { AuthSession } from "./storage.js";
import { requestBackendPermission } from "./permissions.js";

const DEFAULT_API_URL = "http://127.0.0.1:8000";
const $ = <T extends HTMLElement>(id: string): T => {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing workspace element: ${id}`);
  return element as T;
};

const fields = {
  apiUrl: $("api-url") as HTMLInputElement,
  projectId: $("project-id") as HTMLInputElement,
  apiKey: $("api-key") as HTMLInputElement,
  modelName: $("model-name") as HTMLInputElement,
  modelVersion: $("model-version") as HTMLInputElement,
  input: $("input-text") as HTMLTextAreaElement,
  output: $("output-text") as HTMLTextAreaElement,
  context: $("context-text") as HTMLTextAreaElement,
  confirm: $("confirm-submit") as HTMLInputElement,
};

const conversationFields = {
  list: $("conversation-list"),
  status: $("conversation-status"),
  title: $("active-conversation-title"),
  messages: $("conversation-messages"),
  input: $("message-input") as HTMLTextAreaElement,
  taskType: $("assistant-task-type") as HTMLSelectElement,
  shareContext: $("share-context") as HTMLInputElement,
  earlier: $("load-earlier-messages") as HTMLButtonElement,
  save: $("save-message") as HTMLButtonElement,
  generate: $("generate-response") as HTMLButtonElement,
  cancel: $("cancel-generation") as HTMLButtonElement,
  assistantStatus: $("assistant-status"),
  remove: $("delete-conversation") as HTMLButtonElement,
};

function showConversationStatus(message: string, error = false): void {
  conversationFields.status.textContent = message;
  conversationFields.status.classList.toggle("error", error);
}

function hasConversationAccess(): boolean {
  return Boolean(currentSettings.projectId.trim() && authSession);
}

async function requireAuthSession(): Promise<AuthSession> {
  const active = await activeAuthSession(currentSettings.apiBaseUrl);
  if (!active) throw new Error("Sign in to LANTERN first.");
  authSession = active;
  return active;
}

function resetConversationView(): void {
  selectedConversationId = undefined;
  conversationMessagePage = 1;
  conversationMessageTotal = 0;
  conversationFields.list.replaceChildren();
  conversationFields.title.textContent = "No conversation selected";
  conversationFields.messages.replaceChildren();
  conversationFields.input.value = "";
  conversationFields.shareContext.checked = false;
  conversationFields.earlier.hidden = true;
  showConversationStatus("Sign in and select a project you own to load conversations.");
  assistantCapabilities = undefined;
  conversationFields.assistantStatus.textContent =
    "Sign in and select a project to check AI provider availability.";
}

function updateConversationControls(): void {
  const configured = hasConversationAccess();
  const selected = Boolean(selectedConversationId);
  conversationFields.input.disabled = !configured || !selected;
  conversationFields.taskType.disabled = !configured || !selected;
  conversationFields.save.disabled =
    !configured || !selected || !conversationFields.input.value.trim();
  conversationFields.generate.disabled =
    !configured ||
    !selected ||
    !conversationFields.input.value.trim() ||
    assistantCapabilities?.configured !== true;
  conversationFields.cancel.disabled = generationAbort === undefined;
  conversationFields.shareContext.disabled =
    !configured || !selected || !getContextText().trim();
  conversationFields.remove.disabled = !configured || !selected;
  $("new-conversation").toggleAttribute("disabled", !configured);
  $("refresh-conversations").toggleAttribute("disabled", !configured);
}

function isAssistantTaskType(value: string): value is AssistantTaskType {
  return (
    value === "general" ||
    value === "page_understanding" ||
    value === "summarization" ||
    value === "research_synthesis"
  );
}

interface CaptureResponse {
  ok: boolean;
  page?: CapturedPage;
  error?: string;
}

interface CapturedTabResult {
  tabId: number;
  ok: boolean;
  page?: CapturedPage;
  error?: string;
}

interface CaptureTabsResponse {
  ok: boolean;
  pages?: CapturedTabResult[];
  error?: string;
}

interface TabChoice {
  id: number;
  title: string;
  url: string;
}

function conversationError(error: unknown): string {
  if (error instanceof LanternApiError) {
    if (error.statusCode === 401) {
      return "Your LANTERN sign-in expired or was revoked. Sign in again.";
    }
    return `${error.message} (${error.code})`;
  }
  if (
    error instanceof DOMException &&
    (error.name === "TimeoutError" || error.name === "AbortError")
  ) {
    return "The request timed out. Refresh conversation history before retrying; the provider may have completed the request.";
  }
  return error instanceof Error ? error.message : "Unexpected conversation error.";
}

function createConversationButton(conversation: ConversationRecord): HTMLLIElement {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "conversation-entry";
  button.textContent = conversation.title;
  if (conversation.id === selectedConversationId) {
    button.setAttribute("aria-current", "true");
  }
  const updated = document.createElement("small");
  updated.textContent = `Updated ${new Date(conversation.updated_at).toLocaleString()}`;
  button.append(updated);
  button.setAttribute("aria-label", `Open conversation: ${conversation.title}`);
  button.addEventListener("click", () => void selectConversation(conversation));
  item.append(button);
  return item;
}

function createMessageElement(message: ConversationMessage): HTMLElement {
  const article = document.createElement("article");
  article.className = `conversation-message ${message.role}`;
  const heading = document.createElement("small");
  heading.textContent = message.role === "assistant" ? "Assistant" : "You";
  const content = document.createElement("p");
  content.textContent = message.content;
  article.append(heading, content);
  return article;
}

async function renderConversationHistory(): Promise<void> {
  const session = await requireAuthSession();
  const result = await listConversations(
    currentSettings,
    session.accessToken,
    1,
    50,
  );
  conversationFields.list.replaceChildren(
    ...result.items.map((conversation) => createConversationButton(conversation)),
  );
  showConversationStatus(
    result.total > result.items.length
      ? `Showing the 50 most recently updated of ${result.total} conversations.`
      : `${result.total} saved conversation${result.total === 1 ? "" : "s"}.`,
  );
}

async function refreshAssistantCapabilities(): Promise<void> {
  assistantCapabilities = undefined;
  if (!authSession || !currentSettings.projectId.trim()) {
    conversationFields.assistantStatus.textContent =
      "Sign in and select a project to check AI provider availability.";
    updateConversationControls();
    return;
  }
  conversationFields.assistantStatus.textContent = "Checking LANTERN AI configuration…";
  try {
    const session = await requireAuthSession();
    assistantCapabilities = await getAssistantCapabilities(
      currentSettings,
      session.accessToken,
    );
    if (assistantCapabilities.configured) {
      conversationFields.assistantStatus.textContent =
        `Provider configuration is complete for ${assistantCapabilities.provider} ` +
        `(${assistantCapabilities.model}). Connectivity is checked when you generate; ` +
        "provider token usage is reported only when supplied.";
    } else if (assistantCapabilities.missing_configuration.length) {
      conversationFields.assistantStatus.textContent =
        `AI generation is disabled. Configure ${assistantCapabilities.missing_configuration.join(", ")} on the LANTERN backend.`;
    } else {
      conversationFields.assistantStatus.textContent =
        `AI generation is disabled because provider configuration is invalid: ${assistantCapabilities.configuration_errors.join(" ")}`;
    }
  } catch (error) {
    conversationFields.assistantStatus.textContent =
      `Could not check AI provider availability: ${conversationError(error)}`;
  }
  updateConversationControls();
}

async function refreshConversations(): Promise<void> {
  authSession = await activeAuthSession(currentSettings.apiBaseUrl).catch((error: unknown) => {
    showConversationStatus(conversationError(error), true);
    return undefined;
  });
  if (!authSession) {
    $("auth-sign-in").hidden = false;
    $("auth-sign-out").hidden = true;
    showConversationStatus("Sign in to LANTERN to load your private conversations.");
    await refreshAssistantCapabilities();
    updateConversationControls();
    return;
  }
  if (!currentSettings.projectId.trim()) {
    showConversationStatus("Set a project ID in settings to load its conversations.", true);
    await refreshAssistantCapabilities();
    updateConversationControls();
    return;
  }
  try {
    await renderConversationHistory();
    await refreshAssistantCapabilities();
    updateConversationControls();
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  }
}

async function loadConversationMessages(
  conversationId: string,
  options: { preserveEarlier?: boolean } = {},
): Promise<void> {
  const session = await requireAuthSession();
  const preserveEarlier = options.preserveEarlier ?? false;
  const requestedPage = preserveEarlier ? conversationMessagePage - 1 : 1;
  const firstPage = await listConversationMessages(
    currentSettings,
    session.accessToken,
    conversationId,
    requestedPage,
    100,
  );
  let result = firstPage;
  if (!preserveEarlier && firstPage.pages > 1) {
    result = await listConversationMessages(
      currentSettings,
      session.accessToken,
      conversationId,
      firstPage.pages,
      100,
    );
  }

  const elements = result.items.map((message) => createMessageElement(message));
  if (preserveEarlier) {
    conversationFields.messages.prepend(...elements);
  } else {
    conversationFields.messages.replaceChildren(...elements);
  }
  conversationMessagePage = result.page;
  conversationMessageTotal = result.total;
  conversationFields.earlier.hidden = conversationMessagePage <= 1;
}

async function selectConversation(conversation: ConversationRecord): Promise<void> {
  selectedConversationId = conversation.id;
  conversationFields.title.textContent = conversation.title;
  conversationFields.messages.replaceChildren();
  conversationFields.input.value = "";
  conversationFields.shareContext.checked = false;
  updateConversationControls();
  showConversationStatus("Loading saved messages…");
  try {
    await loadConversationMessages(conversation.id);
    await renderConversationHistory();
    showConversationStatus(
      conversationMessageTotal > 100
        ? `Showing the most recent ${Math.min(100, conversationMessageTotal)} of ${conversationMessageTotal} messages.`
        : `${conversationMessageTotal} saved message${conversationMessageTotal === 1 ? "" : "s"}.`,
    );
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  }
}

async function startConversation(): Promise<void> {
  if (!currentSettings.projectId.trim()) {
    showConversationStatus("Sign in and select a project you own first.", true);
    return;
  }
  try {
    const session = await requireAuthSession();
    const conversation = await createConversation(
      currentSettings,
      session.accessToken,
      "New conversation",
    );
    selectedConversationId = conversation.id;
    conversationFields.title.textContent = conversation.title;
    conversationFields.messages.replaceChildren();
    conversationFields.input.value = "";
    conversationFields.shareContext.checked = false;
    conversationMessagePage = 1;
    conversationMessageTotal = 0;
    await renderConversationHistory();
    updateConversationControls();
    showConversationStatus(
      "Private conversation created. Ask LANTERN when a provider is configured, or save messages without generation.",
    );
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  }
}

async function saveConversationMessage(): Promise<void> {
  if (!selectedConversationId) return;
  const message = conversationFields.input.value.trim();
  if (!message) return;

  let content = message;
  if (conversationFields.shareContext.checked) {
    const context = getContextText().trim();
    if (!context) {
      showConversationStatus("Capture or enter context before including it.", true);
      return;
    }
    const source = [
      "User-approved browser context:",
      context,
    ].join("\n");
    content = `${message}\n\n${source}`;
  }
  if (content.length > 100_000) {
    showConversationStatus(
      "Message and selected page context exceed the backend's 100,000-character limit.",
      true,
    );
    return;
  }

  conversationFields.save.disabled = true;
  showConversationStatus("Saving the user message…");
  try {
    const session = await requireAuthSession();
    await appendConversationMessage(
      currentSettings,
      session.accessToken,
      selectedConversationId,
      content,
    );
    conversationFields.input.value = "";
    conversationFields.shareContext.checked = false;
    await loadConversationMessages(selectedConversationId);
    await renderConversationHistory();
    updateConversationControls();
    showConversationStatus(
      "Private message saved. No AI request was made; this action only stores the message.",
    );
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  } finally {
    updateConversationControls();
  }
}

function getAssistantContextSources(): AssistantContextSource[] {
  const notesLength = fields.context.value.trim().length;
  const sourceBudget = Math.max(0, 60_000 - notesLength);
  const perSourceBudget =
    contextSources.length > 0
      ? Math.min(20_000, Math.floor(sourceBudget / contextSources.length))
      : 0;
  return contextSources.map((source) => ({
    source_id: source.sourceId,
    source_type: source.sourceType,
    title: source.title,
    url: source.url,
    captured_at: source.capturedAt,
    content: cleanPageText(source.content, perSourceBudget),
  }));
}

async function generateAssistantResponse(): Promise<void> {
  const capabilities = assistantCapabilities;
  if (!selectedConversationId || !capabilities?.configured) return;
  const message = conversationFields.input.value.trim();
  if (!message) return;
  const taskType = conversationFields.taskType.value;
  if (
    !isAssistantTaskType(taskType) ||
    !capabilities.supported_tasks.includes(taskType)
  ) {
    showConversationStatus("The selected response mode is not supported by this backend.", true);
    return;
  }
  const includeContext = conversationFields.shareContext.checked;
  const contextText = includeContext ? fields.context.value.trim() : "";
  const sourcePayload = includeContext ? getAssistantContextSources() : [];
  if (includeContext && !contextText && !sourcePayload.length) {
    showConversationStatus("Capture a source or enter context before including it.", true);
    return;
  }
  conversationFields.generate.disabled = true;
  conversationFields.generate.textContent = "Generating…";
  conversationFields.assistantStatus.textContent =
    "Sending this request to the configured LANTERN provider…";
  generationAbort = new AbortController();
  updateConversationControls();
  let streamContent = "";
  const liveMessage = document.createElement("article");
  liveMessage.className = "conversation-message assistant";
  const liveHeading = document.createElement("small");
  liveHeading.textContent = "Assistant · streaming";
  const liveBody = document.createElement("p");
  liveBody.textContent = "";
  liveMessage.append(liveHeading, liveBody);
  if (capabilities.streaming_supported) {
    conversationFields.messages.append(liveMessage);
  }
  try {
    const session = await requireAuthSession();
    if (capabilities.streaming_supported) {
      await streamConversationResponse(
        currentSettings,
        session.accessToken,
        selectedConversationId,
        {
          message,
          taskType,
          contextText,
          contextSources: sourcePayload,
        },
        {
          onDelta: (text) => {
            streamContent += text;
            liveBody.textContent = streamContent;
            conversationFields.messages.scrollTop =
              conversationFields.messages.scrollHeight;
          },
          onDone: (done) => {
            const usage =
              done.usage.input_tokens !== null && done.usage.output_tokens !== null
                ? `Provider-reported usage: ${done.usage.input_tokens} input and ${done.usage.output_tokens} output tokens.`
                : "The provider did not report token usage.";
            conversationFields.assistantStatus.textContent =
              `Response streamed and generated by ${done.provider} (${done.model}). ${usage}`;
          },
          onError: (code, message) => {
            showConversationStatus(`${code}: ${message}`, true);
          },
        },
        generationAbort.signal,
      );
    } else {
      const result = await generateConversationResponse(
        currentSettings,
        session.accessToken,
        selectedConversationId,
        {
          message,
          taskType,
          contextText,
          contextSources: sourcePayload,
        },
      );
      const usage =
        result.usage.input_tokens !== null && result.usage.output_tokens !== null
          ? `Provider-reported usage: ${result.usage.input_tokens} input and ${result.usage.output_tokens} output tokens.`
          : "The provider did not report token usage.";
      conversationFields.assistantStatus.textContent =
        `Response generated by ${result.provider} (${result.model}). ${usage}`;
    }
    conversationFields.input.value = "";
    conversationFields.shareContext.checked = false;
    await loadConversationMessages(selectedConversationId);
    await renderConversationHistory();
    showConversationStatus("AI response generated and persisted in this private conversation.");
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      liveMessage.remove();
      conversationFields.assistantStatus.textContent =
        "Generation cancelled. No partial response was persisted.";
      showConversationStatus("Generation cancelled.");
      return;
    }
    conversationFields.assistantStatus.textContent =
      `Generation failed: ${conversationError(error)}`;
    showConversationStatus(conversationError(error), true);
  } finally {
    generationAbort = undefined;
    conversationFields.generate.textContent = "Ask LANTERN";
    updateConversationControls();
  }
}

async function loadEarlierConversationMessages(): Promise<void> {
  if (!selectedConversationId || conversationMessagePage <= 1) return;
  conversationFields.earlier.disabled = true;
  try {
    await loadConversationMessages(selectedConversationId, { preserveEarlier: true });
    const loadedCount = Math.min(
      conversationMessageTotal,
      conversationMessagePage * 100,
    );
    showConversationStatus(
      `Showing ${loadedCount} of ${conversationMessageTotal} saved messages.`,
    );
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  } finally {
    conversationFields.earlier.disabled = false;
  }
}

async function removeConversation(): Promise<void> {
  if (!selectedConversationId) return;
  try {
    const session = await requireAuthSession();
    if (!window.confirm("Delete this conversation and all of its saved messages?")) return;
    await deleteConversation(
      currentSettings,
      session.accessToken,
      selectedConversationId,
    );
    selectedConversationId = undefined;
    conversationFields.title.textContent = "No conversation selected";
    conversationFields.messages.replaceChildren();
    conversationFields.input.value = "";
    conversationFields.earlier.hidden = true;
    await refreshConversations();
    updateConversationControls();
    showConversationStatus("Conversation and its saved messages were deleted.");
  } catch (error) {
    showConversationStatus(conversationError(error), true);
  }
}

let currentSettings: ExtensionSettings = {
  apiBaseUrl: DEFAULT_API_URL,
  projectId: "",
  apiKey: "",
  modelName: "",
  modelVersion: "",
};
let authSession: AuthSession | undefined;
let assistantCapabilities: AssistantProviderStatus | undefined;
let generationAbort: AbortController | undefined;
let contextSources: ContextSource[] = [];
let availableTabs: TabChoice[] = [];
let selectedConversationId: string | undefined;
let conversationMessagePage = 1;
let conversationMessageTotal = 0;

function showMessage(message: string, error = false): void {
  const status = $("submission-status");
  status.textContent = message;
  status.classList.toggle("error", error);
}

function settingsFromForm(): ExtensionSettings {
  return {
    apiBaseUrl: fields.apiUrl.value.trim(),
    projectId: fields.projectId.value.trim(),
    apiKey: fields.apiKey.value.trim(),
    modelName: fields.modelName.value.trim(),
    modelVersion: fields.modelVersion.value.trim(),
  };
}

async function persistSettings(): Promise<void> {
  const nextSettings = settingsFromForm();
  if (
    nextSettings.projectId !== currentSettings.projectId ||
    nextSettings.apiBaseUrl !== currentSettings.apiBaseUrl
  ) {
    resetConversationView();
  }
  currentSettings = nextSettings;
  await saveSettings(currentSettings);
  updateConversationControls();
}

function updatePreview(): void {
  const contextText = getContextText();
  const lengths = {
    input: fields.input.value.length,
    output: fields.output.value.length,
    context: contextText.length,
  };
  $("preview-text").textContent =
    lengths.input + lengths.output + lengths.context > 0
      ? `${lengths.input} input chars · ${lengths.output} response chars · ${lengths.context} context chars · ${contextSources.length} captured sources. Only these edited fields and source metadata will be submitted.`
      : "Nothing will be sent until you review and confirm.";
  $("submit").toggleAttribute(
    "disabled",
    !fields.confirm.checked ||
      !fields.projectId.value.trim() ||
      !fields.apiKey.value.trim() ||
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

function renderResult(runId: string, status: string, scorers: ScorerResult[]): void {
  $("result").removeAttribute("hidden");
  $("run-status").textContent = status;
  $("run-status").className = `status ${status === "completed" ? "ok" : "error"}`;
  $("run-id").textContent = `Run ${runId}`;
  renderScorers(scorers);
}

function scorersFromResults(
  results: Array<{ metrics: { scorers: ScorerResult[] } | null }>,
): ScorerResult[] {
  return results[0]?.metrics?.scorers ?? [];
}

function showApiError(error: unknown): string {
  if (error instanceof LanternApiError) return `${error.message} (${error.code})`;
  return error instanceof Error ? error.message : "Unexpected error.";
}

async function renderHistory(): Promise<void> {
  const list = $("history-list");
  list.replaceChildren();
  const entries = await loadHistory();
  if (!entries.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "No evaluations recorded in this browser session history.";
    list.append(empty);
    return;
  }
  for (const entry of entries) {
    const item = document.createElement("li");
    item.className = "history-item";
    const details = document.createElement("span");
    details.textContent = `${entry.status} · ${new Date(entry.completedAt).toLocaleString()}`;
    const open = document.createElement("button");
    open.type = "button";
    open.className = "secondary";
    open.textContent = "Load";
    open.setAttribute("aria-label", `Load evaluation ${entry.runId}`);
    open.addEventListener("click", () => void openHistoryEntry(entry));
    item.append(details, open);
    list.append(item);
  }
}

async function openHistoryEntry(entry: RecentEvaluation): Promise<void> {
  showMessage("Loading the persisted evaluation…");
  try {
    const evaluation = await getEvaluation(currentSettings, entry.runId);
    renderResult(
      evaluation.evaluation_run.id,
      evaluation.evaluation_run.status,
      scorersFromResults(evaluation.results),
    );
    showMessage("Loaded the persisted evaluation from the configured backend.");
  } catch (error) {
    showMessage(showApiError(error), true);
  }
}

async function restoreSettings(): Promise<void> {
  const saved = await loadSettings();
  fields.apiUrl.value = saved?.apiBaseUrl ?? DEFAULT_API_URL;
  fields.projectId.value = saved?.projectId ?? "";
  fields.apiKey.value = saved?.apiKey ?? "";
  fields.modelName.value = saved?.modelName ?? "";
  fields.modelVersion.value = saved?.modelVersion ?? "";
  currentSettings = settingsFromForm();
}

async function connect(): Promise<void> {
  const status = $("connection-status");
  try {
    if (!(await requestBackendPermission(fields.apiUrl.value.trim()))) {
      throw new Error("Permission to connect to this backend was not granted.");
    }
    await persistSettings();
    await checkBackend(currentSettings.apiBaseUrl);
    status.textContent = "Connected";
    status.className = "status ok";
    showMessage("Backend health check succeeded.");
    await refreshConversations();
  } catch (error) {
    status.textContent = "Unavailable";
    status.className = "status error";
    showMessage(showApiError(error), true);
  }
}

async function signInUser(): Promise<void> {
  const status = $("auth-status");
  status.textContent = "Opening the LANTERN sign-in page…";
  status.classList.remove("error");
  let signedInSession: AuthSession | undefined;
  try {
    authSession = await startUserSignIn(currentSettings);
    signedInSession = authSession;
    $("auth-sign-in").hidden = true;
    $("auth-sign-out").hidden = false;
    status.textContent = `Signed in as ${authSession.user.email}.`;
    const projects = await listOwnedProjects(
      currentSettings.apiBaseUrl,
      authSession.accessToken,
    );
    if (!currentSettings.projectId.trim() && projects.length === 1) {
      fields.projectId.value = projects[0].id;
      await persistSettings();
    }
    if (!projects.some((project) => project.id === currentSettings.projectId)) {
      status.textContent = projects.length
        ? "Signed in. Set an owned project ID in settings to load its conversations."
        : "Signed in, but no project is associated with this account. Ask an administrator to associate one.";
      updateConversationControls();
      return;
    }
    updateConversationControls();
    await refreshConversations();
  } catch (error) {
    authSession = signedInSession;
    status.textContent = conversationError(error);
    status.classList.add("error");
    $("auth-sign-in").hidden = Boolean(authSession);
    $("auth-sign-out").hidden = !authSession;
    updateConversationControls();
  }
}

async function signOutUser(): Promise<void> {
  try {
    await endUserSignIn(currentSettings);
  } catch (error) {
    $("auth-status").textContent = conversationError(error);
    $("auth-status").classList.add("error");
    return;
  }
  authSession = undefined;
  $("auth-sign-in").hidden = false;
  $("auth-sign-out").hidden = true;
  $("auth-status").textContent = "Signed out.";
  resetConversationView();
  updateConversationControls();
}

function getContextText(): string {
  return buildContextText(contextSources, fields.context.value);
}

function getContextSourceReferences(): ContextSourceReference[] {
  return contextSources.map((source) => ({
    sourceId: source.sourceId,
    sourceType: source.sourceType,
    ...(source.tabId === undefined ? {} : { tabId: source.tabId }),
    title: source.title,
    url: source.url,
    capturedAt: source.capturedAt,
    captureStatus: source.captureStatus,
  }));
}

function renderContextSources(): void {
  const list = $("context-sources");
  list.replaceChildren();
  if (!contextSources.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "No captured page sources.";
    list.append(empty);
    $("context-source-status").textContent = "No captured page sources.";
    updatePreview();
    updateConversationControls();
    return;
  }

  for (const source of contextSources) {
    const item = document.createElement("li");
    item.className = "context-source";
    const header = document.createElement("div");
    header.className = "context-source-header";
    const details = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = source.title;
    const url = document.createElement("p");
    url.className = "context-source-url mono";
    url.textContent = source.url;
    const captured = document.createElement("small");
    captured.textContent = `Captured ${new Date(source.capturedAt).toLocaleString()} · ${source.captureStatus}`;
    details.append(title, url, captured);

    const actions = document.createElement("div");
    actions.className = "context-source-actions";
    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.className = "quiet";
    refresh.textContent = "Refresh";
    refresh.setAttribute("aria-label", `Refresh source: ${source.title}`);
    refresh.disabled = source.tabId === undefined;
    refresh.addEventListener("click", () => void refreshContextSource(source.sourceId));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "quiet";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove source: ${source.title}`);
    remove.addEventListener("click", () => {
      contextSources = removeContextSource(contextSources, source.sourceId);
      renderContextSources();
      $("context-source-status").textContent = `Removed ${source.title} from context.`;
    });
    actions.append(refresh, remove);
    header.append(details, actions);

    const content = document.createElement("textarea");
    content.rows = 5;
    content.maxLength = 20_000;
    content.value = source.content;
    content.setAttribute("aria-label", `Captured content from ${source.title}`);
    content.addEventListener("input", () => {
      source.content = content.value;
      updatePreview();
      updateConversationControls();
    });
    item.append(header, content);
    list.append(item);
  }
  $("context-source-status").textContent =
    `${contextSources.length} captured source${contextSources.length === 1 ? "" : "s"}. ` +
    "Review, edit, refresh, or remove each source before sharing.";
  updatePreview();
  updateConversationControls();
}

function addCapturedPage(page: CapturedPage, tabId?: number): "added" | "duplicate" | "limit" {
  const source = createContextSource(
    { ...page, ...(tabId === undefined ? {} : { tabId }) },
  );
  const update = addContextSource(contextSources, source);
  if (update.status === "added") {
    contextSources = update.sources;
    renderContextSources();
  }
  return update.status;
}

async function capturePage(): Promise<void> {
  const pageStatus = $("page-status");
  pageStatus.textContent = "Requesting current-page context…";
  try {
    const response = (await chrome.runtime.sendMessage({
      type: "LANTERN_CAPTURE_ACTIVE_PAGE",
    })) as CaptureResponse;
    if (!response || typeof response.ok !== "boolean") {
      throw new Error("The extension returned an invalid capture response.");
    }
    if (!response.ok || !response.page) {
      pageStatus.textContent =
        response.error ?? "This page cannot be read. You can enter context manually.";
      return;
    }
    const result = addCapturedPage(response.page, response.page.tabId);
    if (result === "duplicate") {
      pageStatus.textContent =
        "This page is already in context. Use its Refresh action or remove it first.";
      return;
    }
    if (result === "limit") {
      pageStatus.textContent =
        `Context is limited to ${MAX_CONTEXT_SOURCES} sources. Remove a source before capturing another.`;
      return;
    }
    if (response.page.selectedText.trim()) fields.output.value = response.page.selectedText;
    pageStatus.textContent = "Page source captured. Review it in the context details.";
    updatePreview();
    updateConversationControls();
  } catch (error) {
    pageStatus.textContent = showApiError(error);
  }
}

function tabPermissionPattern(url: string): string | undefined {
  try {
    const parsed = new URL(url);
    if (
      (parsed.protocol !== "http:" && parsed.protocol !== "https:") ||
      parsed.username ||
      parsed.password
    ) {
      return undefined;
    }
    return `${parsed.origin}/*`;
  } catch {
    return undefined;
  }
}

function displaySourceUrl(url: string): string {
  try {
    const parsed = new URL(url);
    return `${parsed.origin}${parsed.pathname}`;
  } catch {
    return "Unsupported page";
  }
}

async function refreshContextSource(sourceId: string): Promise<void> {
  const source = contextSources.find((item) => item.sourceId === sourceId);
  if (!source?.tabId) {
    $("context-source-status").textContent = "This source no longer has a readable tab.";
    return;
  }
  const origin = tabPermissionPattern(source.url);
  if (!origin) {
    $("context-source-status").textContent = "This source URL is not eligible for capture.";
    return;
  }
  $("context-source-status").textContent = `Requesting access to refresh ${source.title}…`;
  try {
    const permissionGranted = await chrome.permissions.request({ origins: [origin] });
    if (!permissionGranted) {
      $("context-source-status").textContent = "Page access was not granted; the source was unchanged.";
      return;
    }
    const response = (await chrome.runtime.sendMessage({
      type: "LANTERN_CAPTURE_SELECTED_TABS",
      tabIds: [source.tabId],
    })) as CaptureTabsResponse;
    const refreshedPage = response.pages?.find(
      (item) => item.tabId === source.tabId && item.ok && item.page,
    )?.page;
    if (!response.ok || !refreshedPage) {
      throw new Error("The source could not be refreshed; its current content was kept.");
    }
    const refreshed = createContextSource(
      { ...refreshedPage, tabId: source.tabId },
      source.sourceId,
    );
    const otherSources = removeContextSource(contextSources, source.sourceId);
    const update = addContextSource(otherSources, refreshed);
    if (update.status === "duplicate") {
      throw new Error("The refreshed URL duplicates another source; existing content was kept.");
    }
    contextSources = update.sources;
    renderContextSources();
    $("context-source-status").textContent = `Refreshed ${source.title}.`;
  } catch (error) {
    $("context-source-status").textContent =
      error instanceof Error ? error.message : "The source could not be refreshed.";
  }
}

function updateSelectedTabsCount(): void {
  const selected = Array.from(
    $("tab-list").querySelectorAll<HTMLInputElement>('input[type="checkbox"]:checked'),
  );
  $("capture-tabs").toggleAttribute("disabled", selected.length === 0);
  $("tab-status").textContent = selected.length
    ? `${selected.length} tab${selected.length === 1 ? "" : "s"} selected. Content remains unread until capture.`
    : "Select up to five web tabs. Their page content remains unread.";
}

function renderTabChoices(): void {
  const list = $("tab-list");
  list.replaceChildren();
  for (const tab of availableTabs) {
    const item = document.createElement("li");
    const label = document.createElement("label");
    label.className = "tab-choice";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = String(tab.id);
    checkbox.setAttribute("aria-label", `Select tab: ${tab.title || displaySourceUrl(tab.url)}`);
    checkbox.addEventListener("change", updateSelectedTabsCount);
    const details = document.createElement("span");
    details.textContent = `${tab.title || "Untitled page"} · ${displaySourceUrl(tab.url)}`;
    label.append(checkbox, details);
    item.append(label);
    list.append(item);
  }
}

async function listOpenTabs(): Promise<void> {
  const status = $("tab-status");
  status.textContent = "Requesting optional tab-list permission…";
  status.classList.remove("error");
  try {
    const granted = await chrome.permissions.request({ permissions: ["tabs"] });
    if (!granted) {
      status.textContent = "Tab-list permission was not granted. No tabs were read.";
      status.classList.add("error");
      return;
    }
    const tabs = await chrome.tabs.query({ currentWindow: true });
    availableTabs = tabs.flatMap((tab) =>
      tab.id !== undefined && tab.url && tabPermissionPattern(tab.url)
        ? [{ id: tab.id, title: tab.title ?? "", url: tab.url }]
        : [],
    );
    renderTabChoices();
    status.textContent = availableTabs.length
      ? `${availableTabs.length} web tabs listed. Check only the tabs you want to capture.`
      : "No readable web tabs are open.";
    status.classList.remove("error");
  } catch (error) {
    status.textContent =
      error instanceof Error ? error.message : "Could not list open tabs.";
    status.classList.add("error");
  }
}

async function captureSelectedTabs(): Promise<void> {
  const status = $("tab-status");
  const checkboxes = Array.from(
    $("tab-list").querySelectorAll<HTMLInputElement>('input[type="checkbox"]:checked'),
  );
  const selected = checkboxes
    .map((checkbox) => availableTabs.find((tab) => tab.id === Number(checkbox.value)))
    .filter((tab): tab is TabChoice => tab !== undefined);
  if (!selected.length) {
    status.textContent = "Select at least one web tab first.";
    status.classList.add("error");
    return;
  }
  if (selected.length > 5) {
    status.textContent = "Capture is limited to five selected tabs at a time.";
    status.classList.add("error");
    return;
  }

  const requestedOrigins = [...new Set(selected.map((tab) => tabPermissionPattern(tab.url)))];
  const origins = requestedOrigins.filter(
    (origin): origin is string => typeof origin === "string",
  );
  if (origins.length !== requestedOrigins.length) {
    status.textContent = "A selected tab has an unsupported address.";
    status.classList.add("error");
    return;
  }
  status.textContent = "Requesting access only for the selected tab origins…";
  status.classList.remove("error");
  try {
    const granted = await chrome.permissions.request({ origins });
    if (!granted) {
      status.textContent = "Page access was not granted. No selected page was read.";
      status.classList.add("error");
      return;
    }
    const response = (await chrome.runtime.sendMessage({
      type: "LANTERN_CAPTURE_SELECTED_TABS",
      tabIds: selected.map((tab) => tab.id),
    })) as CaptureTabsResponse;
    if (!response.ok || !response.pages) {
      throw new Error(response.error ?? "Selected tabs could not be captured.");
    }
    const captured = response.pages.filter(
      (result): result is CapturedTabResult & { page: CapturedPage } =>
        result.ok && result.page !== undefined,
    );
    if (!captured.length) {
      const failures = response.pages.filter((result) => !result.ok).length;
      throw new Error(
        failures
          ? `None of the selected pages could be read (${failures} restricted or unavailable).`
          : "The selected pages contained no readable content.",
      );
    }
    let addedCount = 0;
    let duplicateCount = 0;
    let limitedCount = 0;
    const unreadableSources = response.pages
      .filter((result) => !result.ok)
      .map((result) => result.error ?? `Tab ${result.tabId} could not be read`);
    for (const result of captured) {
      try {
        const addResult = addCapturedPage(result.page, result.tabId);
        if (addResult === "added") addedCount += 1;
        else if (addResult === "duplicate") duplicateCount += 1;
        else limitedCount += 1;
      } catch (error) {
        const reason =
          error instanceof Error ? error.message : "The page content was unavailable";
        unreadableSources.push(`${result.page.title}: ${reason}`);
      }
    }
    renderContextSources();
    updatePreview();
    status.textContent =
      `Added ${addedCount} page${addedCount === 1 ? "" : "s"} to context` +
      `${duplicateCount ? `; ${duplicateCount} duplicate${duplicateCount === 1 ? "" : "s"} skipped` : ""}` +
      `${limitedCount ? `; ${limitedCount} exceeded the ${MAX_CONTEXT_SOURCES}-source limit` : ""}` +
      `${unreadableSources.length ? `; could not read/add: ${unreadableSources.join("; ")}` : ""}.`;
    status.classList.remove("error");
  } catch (error) {
    status.textContent =
      error instanceof Error ? error.message : "Selected pages could not be captured.";
    status.classList.add("error");
  }
}

async function submit(): Promise<void> {
  $("submit").setAttribute("disabled", "");
  showMessage("Submitting only the approved content…");
  try {
    if (!(await requestBackendPermission(fields.apiUrl.value.trim()))) {
      throw new Error("Permission to connect to this backend was not granted.");
    }
    await persistSettings();
    const response = await submitEvaluationEvent(currentSettings, {
      inputText: fields.input.value,
      outputText: fields.output.value,
      contextText: getContextText(),
      contextSources: getContextSourceReferences(),
    });
    renderResult(
      response.evaluation_run.id,
      response.evaluation_run.status,
      scorersFromResults(response.results),
    );
    await saveHistoryEntry({
      runId: response.evaluation_run.id,
      eventId: response.event_id,
      status: response.evaluation_run.status,
      completedAt: new Date().toISOString(),
    });
    await renderHistory();
    showMessage("Evaluation completed and persisted by LANTERN.");
  } catch (error) {
    showMessage(showApiError(error), true);
  } finally {
    updatePreview();
  }
}

async function applyPendingPopupAction(): Promise<void> {
  const stored = await chrome.storage.session.get("lanternPopupAction");
  const pending = stored.lanternPopupAction;
  if (
    typeof pending !== "object" ||
    pending === null ||
    typeof (pending as { action?: unknown }).action !== "string"
  ) {
    return;
  }
  await chrome.storage.session.remove("lanternPopupAction");
  const action = (pending as { action: string }).action;
  const selectedText =
    typeof (pending as { selectedText?: unknown }).selectedText === "string"
      ? (pending as { selectedText: string }).selectedText
      : "";
  if (action === "summarize_selection") {
    conversationFields.taskType.value = "summarization";
    conversationFields.input.value =
      "Summarize the selected text only. Preserve important qualifications.";
    if (selectedText) {
      fields.context.value = `Selected text:\n${cleanPageText(selectedText, 10_000)}`;
      conversationFields.shareContext.checked = true;
    }
  } else if (action === "explain_selection") {
    conversationFields.taskType.value = "general";
    conversationFields.input.value =
      "Explain the selected text clearly, call out assumptions, and separate facts from interpretation.";
    if (selectedText) {
      fields.context.value = `Selected text:\n${cleanPageText(selectedText, 10_000)}`;
      conversationFields.shareContext.checked = true;
    }
  } else if (action === "summarize_page") {
    conversationFields.taskType.value = "summarization";
    conversationFields.input.value =
      "Summarize the captured current-page context. Cite supplied sources and do not invent missing details.";
    await capturePage();
    conversationFields.shareContext.checked = contextSources.length > 0;
  } else {
    conversationFields.taskType.value = "general";
    conversationFields.input.value = "";
  }
  updatePreview();
  updateConversationControls();
}

async function initialize(): Promise<void> {
  await restoreSettings();
  await renderHistory();
  try {
    authSession = await activeAuthSession(currentSettings.apiBaseUrl);
    if (authSession) {
      $("auth-status").textContent = `Signed in as ${authSession.user.email}.`;
      $("auth-sign-in").hidden = true;
      $("auth-sign-out").hidden = false;
    }
  } catch (error) {
    authSession = undefined;
    $("auth-status").textContent = conversationError(error);
    $("auth-status").classList.add("error");
  }
  await applyPendingPopupAction();
  updatePreview();
  $("capture-page").addEventListener("click", () => void capturePage());
  $("list-tabs").addEventListener("click", () => void listOpenTabs());
  $("capture-tabs").addEventListener("click", () => void captureSelectedTabs());
  $("clear-context").addEventListener("click", () => {
    fields.context.value = "";
    contextSources = [];
    renderContextSources();
    $("page-status").textContent = "Captured context cleared.";
    fields.context.dispatchEvent(new Event("input", { bubbles: true }));
    updatePreview();
  });
  $("connect").addEventListener("click", () => void connect());
  $("submit").addEventListener("click", () => void submit());
  $("confirm-submit").addEventListener("change", updatePreview);
  for (const field of [fields.input, fields.output, fields.context, fields.projectId, fields.apiKey]) {
    field.addEventListener("input", updatePreview);
  }
  $("clear-key").addEventListener("click", async () => {
    fields.apiKey.value = "";
    currentSettings = settingsFromForm();
    await saveSettings(currentSettings);
    $("connection-status").textContent = "Key removed";
    $("connection-status").className = "status";
    resetConversationView();
    updateConversationControls();
    updatePreview();
  });
  $("clear-history").addEventListener("click", async () => {
    await clearHistory();
    await renderHistory();
  });
  $("new-conversation").addEventListener("click", () => void startConversation());
  $("refresh-conversations").addEventListener("click", () => void refreshConversations());
  conversationFields.input.addEventListener("input", updateConversationControls);
  conversationFields.generate.addEventListener("click", () => void generateAssistantResponse());
  conversationFields.cancel.addEventListener("click", () => {
    generationAbort?.abort();
  });
  $("save-message").addEventListener("click", () => void saveConversationMessage());
  $("delete-conversation").addEventListener("click", () => void removeConversation());
  $("load-earlier-messages").addEventListener(
    "click",
    () => void loadEarlierConversationMessages(),
  );
  $("auth-sign-in").addEventListener("click", () => void signInUser());
  $("auth-sign-out").addEventListener("click", () => void signOutUser());
  fields.context.addEventListener("input", updateConversationControls);
  updateConversationControls();
  if (authSession && currentSettings.projectId.trim()) await refreshConversations();
}

void initialize();
