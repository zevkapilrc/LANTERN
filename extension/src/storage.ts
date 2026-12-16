import type { ExtensionSettings, RecentEvaluation } from "./client.js";

const SETTINGS_KEY = "lanternSettings";
const HISTORY_KEY = "lanternHistory";
const WORKSPACE_SESSION_KEY = "lanternAnonymousWorkspace";

export interface AnonymousWorkspace {
  apiBaseUrl: string;
  sessionId: string;
  projectId: string;
}

function isSettings(value: unknown): value is Partial<ExtensionSettings> {
  if (typeof value !== "object" || value === null) return false;
  const settings = value as Record<string, unknown>;
  return ["apiBaseUrl", "projectId", "sessionId", "modelName", "modelVersion"].every(
    (key) => settings[key] === undefined || typeof settings[key] === "string",
  );
}

export async function loadSettings(): Promise<Partial<ExtensionSettings> | undefined> {
  const sessionValues = await chrome.storage.session.get(SETTINGS_KEY);
  const sessionSettings = sessionValues[SETTINGS_KEY];
  if (isSettings(sessionSettings)) {
    const sanitized = sanitizeSettings(sessionSettings);
    await chrome.storage.session.set({ [SETTINGS_KEY]: sanitized });
    await clearLegacyCredentials();
    return sanitized;
  }

  const legacyValues = await chrome.storage.local.get(SETTINGS_KEY);
  const legacySettings = legacyValues[SETTINGS_KEY];
  if (!isSettings(legacySettings)) {
    await clearLegacyCredentials();
    return undefined;
  }

  const sanitized = sanitizeSettings(legacySettings);
  await chrome.storage.session.set({ [SETTINGS_KEY]: sanitized });
  await chrome.storage.local.remove(SETTINGS_KEY);
  await clearLegacyCredentials();
  return sanitized;
}

async function clearLegacyCredentials(): Promise<void> {
  await chrome.storage.session.remove("lanternAuthSession");
}

function sanitizeSettings(value: Partial<ExtensionSettings>): Partial<ExtensionSettings> {
  return {
    ...(typeof value.apiBaseUrl === "string" ? { apiBaseUrl: value.apiBaseUrl } : {}),
    ...(typeof value.modelName === "string" ? { modelName: value.modelName } : {}),
    ...(typeof value.modelVersion === "string" ? { modelVersion: value.modelVersion } : {}),
  };
}

export async function saveSettings(settings: ExtensionSettings): Promise<void> {
  await chrome.storage.session.set({ [SETTINGS_KEY]: sanitizeSettings(settings) });
}

function isAnonymousWorkspace(value: unknown): value is AnonymousWorkspace {
  if (typeof value !== "object" || value === null) return false;
  const session = value as Record<string, unknown>;
  return (
    typeof session.apiBaseUrl === "string" &&
    typeof session.sessionId === "string" &&
    typeof session.projectId === "string"
  );
}

export async function loadAnonymousWorkspace(): Promise<AnonymousWorkspace | undefined> {
  const stored = await chrome.storage.local.get(WORKSPACE_SESSION_KEY);
  return isAnonymousWorkspace(stored[WORKSPACE_SESSION_KEY])
    ? stored[WORKSPACE_SESSION_KEY]
    : undefined;
}

export async function saveAnonymousWorkspace(
  workspace: { session_id: string; project_id: string }, apiBaseUrl: string,
): Promise<AnonymousWorkspace> {
  const session: AnonymousWorkspace = {
    apiBaseUrl,
    sessionId: workspace.session_id,
    projectId: workspace.project_id,
  };
  await chrome.storage.local.set({ [WORKSPACE_SESSION_KEY]: session });
  return session;
}

export async function clearAnonymousWorkspace(): Promise<void> {
  await chrome.storage.local.remove(WORKSPACE_SESSION_KEY);
}

export async function loadHistory(): Promise<RecentEvaluation[]> {
  const stored = await chrome.storage.local.get(HISTORY_KEY);
  const history = stored[HISTORY_KEY];
  if (!Array.isArray(history)) return [];
  return history.filter(
    (entry): entry is RecentEvaluation =>
      typeof entry === "object" &&
      entry !== null &&
      typeof entry.runId === "string" &&
      typeof entry.eventId === "string" &&
      typeof entry.status === "string" &&
      typeof entry.completedAt === "string",
  ).slice(0, 10);
}

export async function saveHistoryEntry(entry: RecentEvaluation): Promise<RecentEvaluation[]> {
  const history = [
    entry,
    ...(await loadHistory()).filter((existing) => existing.runId !== entry.runId),
  ].slice(0, 10);
  await chrome.storage.local.set({ [HISTORY_KEY]: history });
  return history;
}

export async function clearHistory(): Promise<void> {
  await chrome.storage.local.remove(HISTORY_KEY);
}
