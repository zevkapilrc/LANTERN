import { createAnonymousWorkspace, LanternApiError, validateAnonymousWorkspace } from "./client.js";
import { loadAnonymousWorkspace, saveAnonymousWorkspace, type AnonymousWorkspace } from "./storage.js";

export async function activeWorkspace(apiBaseUrl: string): Promise<AnonymousWorkspace> {
  const saved = await loadAnonymousWorkspace();
  if (saved?.apiBaseUrl === apiBaseUrl) {
    try {
      await validateAnonymousWorkspace(apiBaseUrl, saved.sessionId);
      return saved;
    } catch (error) {
      if (!(error instanceof LanternApiError) || error.statusCode !== 401) throw error;
    }
  }
  return saveAnonymousWorkspace(await createAnonymousWorkspace(apiBaseUrl), apiBaseUrl);
}
