export interface ExtensionSettings {
  apiBaseUrl: string;
  projectId: string;
  apiKey: string;
  modelName: string;
  modelVersion: string;
}

export interface ScorerResult {
  scorer_name: string;
  scorer_version: string;
  kind: string;
  unit: string;
  score: number | null;
  status: "scored" | "skipped" | "error";
  explanation: string;
  error_state: string | null;
}

export interface EvaluationEventResponse {
  event_id: string;
  evaluation_run: {
    id: string;
    status: string;
  };
  results: Array<{
    id: string;
    metrics: {
      scorers: ScorerResult[];
    } | null;
  }>;
}

export interface IntegrationEvaluationResponse {
  evaluation_run: {
    id: string;
    status: string;
  };
  results: EvaluationEventResponse["results"];
}

export interface RecentEvaluation {
  runId: string;
  eventId: string;
  status: string;
  completedAt: string;
}

export interface ContextSourceReference {
  sourceId: string;
  sourceType: "page";
  tabId?: number;
  title: string;
  url: string;
  capturedAt: string;
  captureStatus: "captured";
}

export type AssistantTaskType =
  | "general"
  | "summarization"
  | "reasoning"
  | "research_synthesis"
  | "page_understanding"
  | "code_assistance"
  | "document_analysis"
  | "structured_extraction";

export interface AssistantProviderStatus {
  configured: boolean;
  provider: string | null;
  model: string | null;
  missing_configuration: string[];
  configuration_errors: string[];
  streaming_supported: boolean;
  supported_tasks: AssistantTaskType[];
}

export interface AssistantContextSource {
  source_id: string;
  source_type: "page" | "selected_text" | "document" | "manual";
  title: string;
  url?: string;
  captured_at: string;
  content: string;
}

export interface AssistantGenerationResponse {
  user_message: ConversationMessage;
  assistant_message: ConversationMessage;
  provider: string;
  model: string;
  usage: {
    input_tokens: number | null;
    output_tokens: number | null;
  };
}

export interface ConversationRecord {
  id: string;
  project_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  updated_at: string;
}

export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: "Bearer";
  expires_in: number;
  user: AuthUser;
}

export interface OwnedProject {
  id: string;
  owner_id: string;
  name: string;
  description: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
  };
}

export class LanternApiError extends Error {
  constructor(
    message: string,
    readonly statusCode: number,
    readonly code: string,
  ) {
    super(message);
    this.name = "LanternApiError";
  }
}

async function ensureSuccess(response: Response): Promise<Response> {
  if (response.ok) return response;
  let body: ApiErrorBody = {};
  try {
    body = (await response.json()) as ApiErrorBody;
  } catch {
    // The response may be empty or non-JSON; status remains the primary error.
  }
  throw new LanternApiError(
    body.error?.message ?? `LANTERN API request failed (${response.status}).`,
    response.status,
    body.error?.code ?? "request_failed",
  );
}

export function apiUrl(baseUrl: string, path: string): string {
  const parsed = new URL(baseUrl);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Backend URL must use HTTP or HTTPS.");
  }
  if (parsed.username || parsed.password) {
    throw new Error("Backend URL must not contain embedded credentials.");
  }
  if (
    parsed.protocol === "http:" &&
    !["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname)
  ) {
    throw new Error("HTTPS is required except for localhost development.");
  }
  return `${parsed.toString().replace(/\/+$/, "")}${path}`;
}

export async function exchangeAuthorizationCode(
  baseUrl: string,
  input: {
    code: string;
    codeVerifier: string;
    redirectUri: string;
  },
  fetcher: typeof fetch = fetch,
): Promise<AuthTokenResponse> {
  const response = await ensureSuccess(
    await fetcher(apiUrl(baseUrl, "/api/v1/auth/token"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        grant_type: "authorization_code",
        client_id: "lantern-browser-extension",
        code: input.code,
        code_verifier: input.codeVerifier,
        redirect_uri: input.redirectUri,
      }),
      signal: AbortSignal.timeout(10_000),
    }),
  );
  return (await response.json()) as AuthTokenResponse;
}

export async function refreshAuthorizationToken(
  baseUrl: string,
  refreshToken: string,
  fetcher: typeof fetch = fetch,
): Promise<AuthTokenResponse> {
  const response = await ensureSuccess(
    await fetcher(apiUrl(baseUrl, "/api/v1/auth/token"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        grant_type: "refresh_token",
        client_id: "lantern-browser-extension",
        refresh_token: refreshToken,
      }),
      signal: AbortSignal.timeout(10_000),
    }),
  );
  return (await response.json()) as AuthTokenResponse;
}

export async function listOwnedProjects(
  baseUrl: string,
  accessToken: string,
  fetcher: typeof fetch = fetch,
): Promise<OwnedProject[]> {
  const response = await ensureSuccess(
    await fetcher(apiUrl(baseUrl, "/api/v1/auth/me/projects"), {
      headers: { Authorization: `Bearer ${accessToken}` },
      signal: AbortSignal.timeout(10_000),
    }),
  );
  return (await response.json()) as OwnedProject[];
}

export async function checkBackend(
  baseUrl: string,
  fetcher: typeof fetch = fetch,
): Promise<void> {
  await ensureSuccess(
    await fetcher(apiUrl(baseUrl, "/health"), {
      method: "GET",
      signal: AbortSignal.timeout(5_000),
    }),
  );
}

export async function submitEvaluationEvent(
  settings: ExtensionSettings,
  event: {
    inputText: string;
    outputText: string;
    contextText?: string;
    pageTitle?: string;
    pageUrl?: string;
    contextSources?: ContextSourceReference[];
  },
  fetcher: typeof fetch = fetch,
): Promise<EvaluationEventResponse> {
  if (!settings.projectId.trim() || !settings.apiKey.trim()) {
    throw new Error("Configure a project ID and project API key first.");
  }
  const payload = {
    project_id: settings.projectId.trim(),
    source_type: "BROWSER_EXTENSION",
    model_name: settings.modelName.trim() || undefined,
    model_version: settings.modelVersion.trim() || undefined,
    input_text: event.inputText,
    output_text: event.outputText,
    context_text: event.contextText?.trim() || undefined,
    metadata_json: {
      capture_mode: "user_selected_or_manual",
      ...(event.pageTitle ? { source_title: event.pageTitle } : {}),
      ...(event.pageUrl ? { source_url: event.pageUrl } : {}),
      ...(event.contextSources?.length
        ? {
            context_sources: event.contextSources.map((source) => ({
              source_id: source.sourceId,
              ...(source.tabId === undefined ? {} : { tab_id: source.tabId }),
              source_type: source.sourceType,
              title: source.title,
              url: source.url,
              captured_at: source.capturedAt,
              capture_status: source.captureStatus,
            })),
          }
        : {}),
    },
    timestamp: new Date().toISOString(),
  };
  const response = await ensureSuccess(
    await fetcher(apiUrl(settings.apiBaseUrl, "/api/v1/integrations/events"), {
      method: "POST",
      headers: {
        Authorization: `Bearer ${settings.apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(30_000),
    }),
  );
  return (await response.json()) as EvaluationEventResponse;
}

export async function getEvaluation(
  settings: ExtensionSettings,
  runId: string,
  fetcher: typeof fetch = fetch,
): Promise<IntegrationEvaluationResponse> {
  const response = await ensureSuccess(
    await fetcher(
      apiUrl(
        settings.apiBaseUrl,
        `/api/v1/integrations/evaluations/${encodeURIComponent(runId)}`,
      ),
      {
        headers: { Authorization: `Bearer ${settings.apiKey}` },
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
  return (await response.json()) as IntegrationEvaluationResponse;
}

function conversationUrl(settings: ExtensionSettings, path: string): string {
  if (!settings.projectId.trim()) {
    throw new Error("Configure an owned project ID first.");
  }
  return apiUrl(
    settings.apiBaseUrl,
    `/api/v1/user/projects/${encodeURIComponent(settings.projectId.trim())}/conversations${path}`,
  );
}

export async function getAssistantCapabilities(
  settings: ExtensionSettings,
  accessToken: string,
  fetcher: typeof fetch = fetch,
): Promise<AssistantProviderStatus> {
  if (!settings.projectId.trim()) {
    throw new Error("Configure an owned project ID first.");
  }
  const response = await ensureSuccess(
    await fetcher(
      apiUrl(
        settings.apiBaseUrl,
        `/api/v1/user/projects/${encodeURIComponent(settings.projectId.trim())}/assistant/capabilities`,
      ),
      {
        headers: conversationHeaders(accessToken),
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
  return (await response.json()) as AssistantProviderStatus;
}

export async function generateConversationResponse(
  settings: ExtensionSettings,
  accessToken: string,
  conversationId: string,
  input: {
    message: string;
    taskType: AssistantTaskType;
    contextText?: string;
    contextSources?: AssistantContextSource[];
  },
  fetcher: typeof fetch = fetch,
): Promise<AssistantGenerationResponse> {
  const response = await ensureSuccess(
    await fetcher(
      conversationUrl(
        settings,
        `/${encodeURIComponent(conversationId)}/generate`,
      ),
      {
        method: "POST",
        headers: conversationHeaders(accessToken),
        body: JSON.stringify({
          message: input.message,
          task_type: input.taskType,
          context_text: input.contextText ?? "",
          context_sources: input.contextSources ?? [],
        }),
        signal: AbortSignal.timeout(180_000),
      },
    ),
  );
  return (await response.json()) as AssistantGenerationResponse;
}

export interface AssistantStreamDone {
  type: "done";
  provider: string;
  model: string;
  usage: {
    input_tokens: number | null;
    output_tokens: number | null;
  };
}

export interface AssistantStreamCallbacks {
  onDelta: (text: string) => void;
  onDone: (done: AssistantStreamDone) => void;
  onError: (code: string, message: string) => void;
}

export async function streamConversationResponse(
  settings: ExtensionSettings,
  accessToken: string,
  conversationId: string,
  input: {
    message: string;
    taskType: AssistantTaskType;
    contextText?: string;
    contextSources?: AssistantContextSource[];
  },
  callbacks: AssistantStreamCallbacks,
  signal?: AbortSignal,
  fetcher: typeof fetch = fetch,
): Promise<void> {
  const response = await fetcher(
    conversationUrl(
      settings,
      `/${encodeURIComponent(conversationId)}/generate/stream`,
    ),
    {
      method: "POST",
      headers: conversationHeaders(accessToken),
      body: JSON.stringify({
        message: input.message,
        task_type: input.taskType,
        context_text: input.contextText ?? "",
        context_sources: input.contextSources ?? [],
      }),
      signal,
    },
  );
  await ensureSuccess(response);
  if (!response.body) {
    throw new Error("The provider stream returned no response body.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      for (const line of frame.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        let payload: {
          type?: "delta" | "done" | "error";
          text?: string;
          code?: string;
          message?: string;
          provider?: string;
          model?: string;
          usage?: { input_tokens: number | null; output_tokens: number | null };
        };
        try {
          payload = JSON.parse(line.slice(6)) as typeof payload;
        } catch {
          continue;
        }
        if (payload.type === "delta" && payload.text) {
          callbacks.onDelta(payload.text);
        } else if (payload.type === "done") {
          callbacks.onDone({
            type: "done",
            provider: payload.provider ?? "unknown",
            model: payload.model ?? "unknown",
            usage: payload.usage ?? { input_tokens: null, output_tokens: null },
          });
        } else if (payload.type === "error") {
          callbacks.onError(
            payload.code ?? "ai_stream_error",
            payload.message ?? "The AI stream failed.",
          );
        }
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}

function conversationHeaders(accessToken: string): Record<string, string> {
  if (!accessToken.trim()) throw new Error("Sign in to LANTERN first.");
  return {
    Authorization: `Bearer ${accessToken.trim()}`,
    "Content-Type": "application/json",
  };
}

function paginationQuery(page: number, pageSize: number): string {
  if (!Number.isInteger(page) || page < 1) {
    throw new Error("Page must be a positive integer.");
  }
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 100) {
    throw new Error("Page size must be an integer between 1 and 100.");
  }
  return `?page=${page}&page_size=${pageSize}`;
}

export async function listConversations(
  settings: ExtensionSettings,
  accessToken: string,
  page = 1,
  pageSize = 50,
  fetcher: typeof fetch = fetch,
): Promise<Page<ConversationRecord>> {
  const response = await ensureSuccess(
    await fetcher(
      conversationUrl(settings, paginationQuery(page, pageSize)),
      {
        headers: conversationHeaders(accessToken),
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
  return (await response.json()) as Page<ConversationRecord>;
}

export async function createConversation(
  settings: ExtensionSettings,
  accessToken: string,
  title: string,
  fetcher: typeof fetch = fetch,
): Promise<ConversationRecord> {
  const response = await ensureSuccess(
    await fetcher(conversationUrl(settings, ""), {
      method: "POST",
      headers: conversationHeaders(accessToken),
      body: JSON.stringify({ title }),
      signal: AbortSignal.timeout(10_000),
    }),
  );
  return (await response.json()) as ConversationRecord;
}

export async function listConversationMessages(
  settings: ExtensionSettings,
  accessToken: string,
  conversationId: string,
  page = 1,
  pageSize = 100,
  fetcher: typeof fetch = fetch,
): Promise<Page<ConversationMessage>> {
  const response = await ensureSuccess(
    await fetcher(
      conversationUrl(
        settings,
        `/${encodeURIComponent(conversationId)}/messages${paginationQuery(page, pageSize)}`,
      ),
      {
        headers: conversationHeaders(accessToken),
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
  return (await response.json()) as Page<ConversationMessage>;
}

export async function appendConversationMessage(
  settings: ExtensionSettings,
  accessToken: string,
  conversationId: string,
  content: string,
  fetcher: typeof fetch = fetch,
): Promise<ConversationMessage> {
  const response = await ensureSuccess(
    await fetcher(
      conversationUrl(
        settings,
        `/${encodeURIComponent(conversationId)}/messages`,
      ),
      {
        method: "POST",
        headers: conversationHeaders(accessToken),
        body: JSON.stringify({ content }),
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
  return (await response.json()) as ConversationMessage;
}

export async function deleteConversation(
  settings: ExtensionSettings,
  accessToken: string,
  conversationId: string,
  fetcher: typeof fetch = fetch,
): Promise<void> {
  await ensureSuccess(
    await fetcher(
      conversationUrl(settings, `/${encodeURIComponent(conversationId)}`),
      {
        method: "DELETE",
        headers: conversationHeaders(accessToken),
        signal: AbortSignal.timeout(10_000),
      },
    ),
  );
}
