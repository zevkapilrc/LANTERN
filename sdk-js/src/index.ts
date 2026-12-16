export interface LanternClientOptions {
  baseUrl: string;
  accessToken: string;
  timeoutMs?: number;
  fetcher?: typeof fetch;
}

export interface Conversation {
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
  metadata_json?: Record<string, unknown>;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface AssistantContextSource {
  source_id: string;
  source_type: "page" | "selected_text" | "document" | "manual";
  title: string;
  url?: string;
  captured_at: string;
  content: string;
}

export interface AssistantGeneration {
  user_message: ConversationMessage;
  assistant_message: ConversationMessage;
  provider: string;
  model: string;
  usage: {
    input_tokens: number | null;
    output_tokens: number | null;
  };
}

export interface KnowledgeItem {
  id: string;
  owner_user_id: string;
  project_id: string;
  title: string;
  item_type: "webpage" | "selected_text" | "research" | "note" | "reference";
  content: string;
  source_url: string | null;
  tags: string[];
  metadata: Record<string, unknown>;
  archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface TavilyStatus {
  configured: boolean;
  search_depths: Array<"basic" | "advanced">;
  message: string;
}

export interface TavilySource {
  title: string;
  url: string;
  content: string;
  score: number | null;
  published_date: string | null;
}

export interface TavilySearchRead {
  id: string;
  query: string;
  search_depth: "basic" | "advanced";
  result_count: number;
  results: TavilySource[];
  created_at: string;
}

export class LanternSdkError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
  }
}

export class LanternClient {
  readonly baseUrl: string;
  readonly accessToken: string;
  readonly timeoutMs: number;
  private readonly fetcher: typeof fetch;

  constructor(options: LanternClientOptions) {
    const parsed = new URL(options.baseUrl);
    if (
      parsed.protocol !== "https:" &&
      !["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname)
    ) {
      throw new Error("HTTPS is required except for localhost.");
    }
    if (parsed.username || parsed.password) throw new Error("Credentials must not be in the URL.");
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.accessToken = options.accessToken;
    this.timeoutMs = options.timeoutMs ?? 180_000;
    this.fetcher = options.fetcher ?? globalThis.fetch;
  }

  private async request<T>(
    path: string,
    init: RequestInit = {},
  ): Promise<T> {
    const response = await this.fetcher(this.baseUrl + path, {
      ...init,
      headers: {
        Authorization: `Bearer ${this.accessToken}`,
        "Content-Type": "application/json",
        ...(init.headers ?? {}),
      },
      signal: init.signal ?? AbortSignal.timeout(this.timeoutMs),
    });
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (!response.ok) {
      const error = body && typeof body === "object"
        ? (body as { error?: { code?: string; message?: string } }).error
        : undefined;
      throw new LanternSdkError(
        error?.message ?? `LANTERN request failed (${response.status}).`,
        response.status,
        error?.code ?? "request_failed",
      );
    }
    return body as T;
  }

  private projectPath(projectId: string, path: string): string {
    return `/api/v1/user/projects/${encodeURIComponent(projectId)}${path}`;
  }

  async createConversation(projectId: string, title: string): Promise<Conversation> {
    return this.request(this.projectPath(projectId, "/conversations"), {
      method: "POST",
      body: JSON.stringify({ title }),
    });
  }

  async listConversations(projectId: string, page = 1, pageSize = 20): Promise<Page<Conversation>> {
    return this.request(
      this.projectPath(projectId, `/conversations?page=${page}&page_size=${pageSize}`),
    );
  }

  async updateConversation(projectId: string, conversationId: string, title: string): Promise<Conversation> {
    return this.request(
      this.projectPath(projectId, `/conversations/${encodeURIComponent(conversationId)}`),
      { method: "PATCH", body: JSON.stringify({ title }) },
    );
  }

  async deleteConversation(projectId: string, conversationId: string): Promise<void> {
    await this.request(
      this.projectPath(projectId, `/conversations/${encodeURIComponent(conversationId)}`),
      { method: "DELETE" },
    );
  }

  async listMessages(projectId: string, conversationId: string, page = 1, pageSize = 20): Promise<Page<ConversationMessage>> {
    return this.request(
      this.projectPath(
        projectId,
        `/conversations/${encodeURIComponent(conversationId)}/messages?page=${page}&page_size=${pageSize}`,
      ),
    );
  }

  async generate(
    projectId: string,
    conversationId: string,
    input: {
      message: string;
      taskType?: "general" | "summarization" | "reasoning" | "research_synthesis" | "page_understanding" | "code_assistance" | "document_analysis" | "structured_extraction";
      contextText?: string;
      contextSources?: AssistantContextSource[];
    },
  ): Promise<AssistantGeneration> {
    return this.request(
      this.projectPath(projectId, `/conversations/${encodeURIComponent(conversationId)}/generate`),
      {
        method: "POST",
        body: JSON.stringify({
          message: input.message,
          task_type: input.taskType ?? "general",
          context_text: input.contextText ?? "",
          context_sources: input.contextSources ?? [],
        }),
      },
    );
  }

  async getResearchStatus(projectId: string): Promise<TavilyStatus> {
    return this.request(this.projectPath(projectId, "/research/status"));
  }

  async search(
    projectId: string,
    query: string,
    searchDepth: "basic" | "advanced" = "basic",
    maxResults = 5,
  ): Promise<TavilySearchRead> {
    return this.request(this.projectPath(projectId, "/research/search"), {
      method: "POST",
      body: JSON.stringify({ query, search_depth: searchDepth, max_results: maxResults }),
    });
  }

  async createKnowledgeItem(
    projectId: string,
    input: {
      title: string;
      itemType: "webpage" | "selected_text" | "research" | "note" | "reference";
      content: string;
      sourceUrl?: string;
      tags?: string[];
      metadata?: Record<string, unknown>;
    },
  ): Promise<KnowledgeItem> {
    return this.request(this.projectPath(projectId, "/library"), {
      method: "POST",
      body: JSON.stringify({
        title: input.title,
        item_type: input.itemType,
        content: input.content,
        source_url: input.sourceUrl ?? null,
        tags: input.tags ?? [],
        metadata: input.metadata ?? {},
      }),
    });
  }

  async listKnowledgeItems(
    projectId: string,
    options: { page?: number; pageSize?: number; query?: string; itemType?: string; archived?: boolean } = {},
  ): Promise<Page<KnowledgeItem>> {
    const params = new URLSearchParams({
      page: String(options.page ?? 1),
      page_size: String(options.pageSize ?? 20),
      archived: String(options.archived ?? false),
    });
    if (options.query) params.set("query", options.query);
    if (options.itemType) params.set("item_type", options.itemType);
    return this.request(this.projectPath(projectId, `/library?${params.toString()}`));
  }

  async updateKnowledgeItem(
    projectId: string,
    itemId: string,
    patch: Partial<{
      title: string;
      itemType: "webpage" | "selected_text" | "research" | "note" | "reference";
      content: string;
      sourceUrl: string | null;
      tags: string[];
      metadata: Record<string, unknown>;
      archived: boolean;
    }>,
  ): Promise<KnowledgeItem> {
    const body: Record<string, unknown> = {};
    if (patch.title !== undefined) body.title = patch.title;
    if (patch.itemType !== undefined) body.item_type = patch.itemType;
    if (patch.content !== undefined) body.content = patch.content;
    if (patch.sourceUrl !== undefined) body.source_url = patch.sourceUrl;
    if (patch.tags !== undefined) body.tags = patch.tags;
    if (patch.metadata !== undefined) body.metadata = patch.metadata;
    if (patch.archived !== undefined) body.archived = patch.archived;
    return this.request(
      this.projectPath(projectId, `/library/${encodeURIComponent(itemId)}`),
      { method: "PATCH", body: JSON.stringify(body) },
    );
  }

  async deleteKnowledgeItem(projectId: string, itemId: string): Promise<void> {
    await this.request(
      this.projectPath(projectId, `/library/${encodeURIComponent(itemId)}`),
      { method: "DELETE" },
    );
  }
}
