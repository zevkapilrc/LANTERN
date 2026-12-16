import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const clientModuleUrl = process.env.LANTERN_TEST_DIST_DIR
  ? pathToFileURL(resolve(process.env.LANTERN_TEST_DIST_DIR, "client.js")).href
  : new URL("../dist/client.js", import.meta.url);
const {
  appendConversationMessage,
  checkBackend,
  createConversation,
  deleteConversation,
  exchangeAuthorizationCode,
  generateConversationResponse,
  getAssistantCapabilities,
  LanternApiError,
  listConversationMessages,
  listConversations,
  listOwnedProjects,
  refreshAuthorizationToken,
  submitEvaluationEvent,
} = await import(clientModuleUrl);

const settings = {
  apiBaseUrl: "http://127.0.0.1:8000",
  projectId: "project-id",
  apiKey: "lntr-secret",
  modelName: "",
  modelVersion: "",
};
const userToken = "lnt_access_test-session";

test("event submission uses the shared authenticated API and source type", async () => {
  let requestUrl = "";
  let requestInit;
  const fetcher = async (url, init) => {
    requestUrl = url;
    requestInit = init;
    return new Response(
      JSON.stringify({
        event_id: "event-id",
        evaluation_run: { id: "run-id", status: "completed" },
        results: [],
      }),
      { status: 201, headers: { "content-type": "application/json" } },
    );
  };
  const result = await submitEvaluationEvent(
    {
      apiBaseUrl: "http://127.0.0.1:8000/",
      projectId: "project-id",
      apiKey: "lntr-secret",
      modelName: "",
      modelVersion: "",
    },
    { inputText: "Question", outputText: "Answer" },
    fetcher,
  );
  assert.equal(requestUrl, "http://127.0.0.1:8000/api/v1/integrations/events");
  assert.equal(requestInit.headers.Authorization, "Bearer lntr-secret");
  const body = JSON.parse(requestInit.body);
  assert.equal(body.source_type, "BROWSER_EXTENSION");
  assert.equal(body.project_id, "project-id");
  assert.equal(body.input_text, "Question");
  assert.deepEqual(body.metadata_json, { capture_mode: "user_selected_or_manual" });
  assert.equal(result.evaluation_run.id, "run-id");
});

test("backend health errors preserve structured API error information", async () => {
  await assert.rejects(
    checkBackend("http://127.0.0.1:8000", async () =>
      new Response(
        JSON.stringify({
          error: { code: "database_unavailable", message: "Database unavailable." },
        }),
        { status: 503, headers: { "content-type": "application/json" } },
      ),
    ),
    (error) =>
      error instanceof LanternApiError &&
      error.statusCode === 503 &&
      error.code === "database_unavailable",
  );
});

test("invalid URL schemes and missing project credentials fail before submission", async () => {
  await assert.rejects(checkBackend("file:///tmp/api"), /HTTP or HTTPS/);
  await assert.rejects(checkBackend("http://lantern.example"), /HTTPS is required/);
  await assert.rejects(checkBackend("https://user:pass@lantern.example"), /embedded credentials/);
  await assert.rejects(
    submitEvaluationEvent(
      {
        apiBaseUrl: "http://127.0.0.1:8000",
        projectId: "",
        apiKey: "",
        modelName: "",
        modelVersion: "",
      },
      { inputText: "Question", outputText: "Answer" },
      fetch,
    ),
    /Configure a project ID and project API key/,
  );
});

test("conversation client uses user-authenticated, owner-scoped API contracts", async () => {
  const calls = [];
  const conversation = {
    id: "conversation-id",
    project_id: "project-id",
    title: "Research",
    created_at: "2026-12-16T10:00:00Z",
    updated_at: "2026-12-16T10:00:00Z",
  };
  const message = {
    id: "message-id",
    conversation_id: "conversation-id",
    role: "user",
    content: "Compare these sources.",
    created_at: "2026-12-16T10:01:00Z",
    updated_at: "2026-12-16T10:01:00Z",
  };
  const responses = [
    new Response(JSON.stringify(conversation), { status: 201 }),
    new Response(
      JSON.stringify({
        items: [conversation],
        total: 1,
        page: 2,
        page_size: 10,
        pages: 2,
      }),
      { status: 200 },
    ),
    new Response(JSON.stringify(message), { status: 201 }),
    new Response(
      JSON.stringify({
        items: [message],
        total: 1,
        page: 1,
        page_size: 100,
        pages: 1,
      }),
      { status: 200 },
    ),
    new Response(null, { status: 204 }),
  ];
  const fetcher = async (url, init) => {
    calls.push({ url, init });
    return responses.shift();
  };

  assert.equal(
    (await createConversation(settings, userToken, "Research", fetcher)).id,
    conversation.id,
  );
  const history = await listConversations(settings, userToken, 2, 10, fetcher);
  assert.equal(history.items[0].id, conversation.id);
  assert.equal(
    (
      await appendConversationMessage(
        settings,
        userToken,
        conversation.id,
        message.content,
        fetcher,
      )
    ).role,
    "user",
  );
  const messages = await listConversationMessages(
    settings,
    userToken,
    conversation.id,
    1,
    100,
    fetcher,
  );
  assert.equal(messages.items[0].content, message.content);
  await deleteConversation(settings, userToken, conversation.id, fetcher);

  assert.deepEqual(
    calls.map(({ url, init }) => [url, init.method ?? "GET"]),
    [
      ["http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations", "POST"],
      [
        "http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations?page=2&page_size=10",
        "GET",
      ],
      [
        "http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations/conversation-id/messages",
        "POST",
      ],
      [
        "http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations/conversation-id/messages?page=1&page_size=100",
        "GET",
      ],
      [
        "http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations/conversation-id",
        "DELETE",
      ],
    ],
  );
  for (const { init } of calls) {
    assert.equal(init.headers.Authorization, `Bearer ${userToken}`);
    assert.ok(init.signal instanceof AbortSignal);
  }
  assert.deepEqual(JSON.parse(calls[0].init.body), { title: "Research" });
  assert.deepEqual(JSON.parse(calls[2].init.body), { content: message.content });
});

test("assistant capability and generation calls use user auth and preserve context metadata", async () => {
  const requests = [];
  const fetcher = async (url, init) => {
    requests.push({ url, init });
    if (url.endsWith("/assistant/capabilities")) {
      return new Response(
        JSON.stringify({
          configured: true,
          provider: "local",
          model: "test-model",
          missing_configuration: [],
          configuration_errors: [],
          streaming_supported: false,
          supported_tasks: ["general"],
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return new Response(
      JSON.stringify({
        user_message: { id: "user-message", role: "user", content: "Explain this." },
        assistant_message: {
          id: "assistant-message",
          role: "assistant",
          content: "A real provider response.",
        },
        provider: "local",
        model: "test-model",
        usage: { input_tokens: 12, output_tokens: 8 },
      }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
  };

  const capabilities = await getAssistantCapabilities(settings, userToken, fetcher);
  assert.equal(capabilities.configured, true);
  const result = await generateConversationResponse(
    settings,
    userToken,
    "conversation-id",
    {
      message: "Explain this.",
      taskType: "page_understanding",
      contextText: "User notes.",
      contextSources: [
        {
          source_id: "source-id",
          source_type: "page",
          title: "Page title",
          url: "https://example.test/article",
          captured_at: "2026-12-16T10:00:00Z",
          content: "Source text.",
        },
      ],
    },
    fetcher,
  );
  assert.equal(result.assistant_message.content, "A real provider response.");
  assert.equal(requests[0].init.headers.Authorization, `Bearer ${userToken}`);
  assert.equal(requests[0].url, "http://127.0.0.1:8000/api/v1/user/projects/project-id/assistant/capabilities");
  assert.equal(requests[1].init.headers.Authorization, `Bearer ${userToken}`);
  assert.equal(
    requests[1].url,
    "http://127.0.0.1:8000/api/v1/user/projects/project-id/conversations/conversation-id/generate",
  );
  assert.deepEqual(JSON.parse(requests[1].init.body), {
    message: "Explain this.",
    task_type: "page_understanding",
    context_text: "User notes.",
    context_sources: [
      {
        source_id: "source-id",
        source_type: "page",
        title: "Page title",
        url: "https://example.test/article",
        captured_at: "2026-12-16T10:00:00Z",
        content: "Source text.",
      },
    ],
  });
});

test("conversation client reports expired credentials and rejects invalid pagination", async () => {
  await assert.rejects(
    listConversations(settings, userToken, 1, 101, async () => {
      throw new Error("Fetch must not be called for invalid pagination.");
    }),
    /between 1 and 100/,
  );
  await assert.rejects(
    listConversations(settings, userToken, 1, 20, async () =>
      new Response(
        JSON.stringify({
          error: { code: "invalid_user_token", message: "The user access token is invalid." },
        }),
        { status: 401, headers: { "content-type": "application/json" } },
      ),
    ),
    (error) => error instanceof LanternApiError && error.statusCode === 401,
  );
});

test("PKCE token exchange and owned-project lookup use user auth contracts", async () => {
  const requests = [];
  const tokens = {
    access_token: "lnt_access_example",
    refresh_token: "lnt_refresh_example",
    token_type: "Bearer",
    expires_in: 900,
    user: { id: "user-id", email: "person@example.test", display_name: "Person" },
  };
  const fetcher = async (url, init) => {
    requests.push({ url, init });
    if (url.endsWith("/auth/me/projects")) {
      return new Response(
        JSON.stringify([
          {
            id: "project-id",
            owner_id: "user-id",
            name: "Owned project",
            description: null,
          },
        ]),
        { status: 200 },
      );
    }
    return new Response(JSON.stringify(tokens), { status: 200 });
  };

  const auth = await exchangeAuthorizationCode(settings.apiBaseUrl, {
    code: "one-time-code",
    codeVerifier: "v".repeat(43),
    redirectUri: "https://extension.chromiumapp.org/",
  }, fetcher);
  assert.equal(auth.access_token, tokens.access_token);
  const refreshed = await refreshAuthorizationToken(
    settings.apiBaseUrl,
    tokens.refresh_token,
    fetcher,
  );
  assert.equal(refreshed.refresh_token, tokens.refresh_token);
  const projects = await listOwnedProjects(
    settings.apiBaseUrl,
    tokens.access_token,
    fetcher,
  );
  assert.equal(projects[0].owner_id, "user-id");

  assert.deepEqual(
    requests.map(({ url, init }) => [url, init.method, JSON.parse(init.body ?? "{}")]),
    [
      [
        "http://127.0.0.1:8000/api/v1/auth/token",
        "POST",
        {
          grant_type: "authorization_code",
          client_id: "lantern-browser-extension",
          code: "one-time-code",
          code_verifier: "v".repeat(43),
          redirect_uri: "https://extension.chromiumapp.org/",
        },
      ],
      [
        "http://127.0.0.1:8000/api/v1/auth/token",
        "POST",
        {
          grant_type: "refresh_token",
          client_id: "lantern-browser-extension",
          refresh_token: tokens.refresh_token,
        },
      ],
      [
        "http://127.0.0.1:8000/api/v1/auth/me/projects",
        undefined,
        {},
      ],
    ],
  );
  assert.equal(
    requests[2].init.headers.Authorization,
    `Bearer ${tokens.access_token}`,
  );
});
