# LANTERN TypeScript SDK

The SDK calls LANTERN anonymous workspace endpoints. Create a workspace once and retain its session ID in your trusted application storage. A session ID grants access to that workspace and must be treated as a private capability; do not embed it in a public client.

```typescript
import { createAnonymousWorkspace, LanternClient } from "@lantern/browser-intelligence-sdk";

const workspace = await createAnonymousWorkspace("http://127.0.0.1:8000");

const client = new LanternClient({
  baseUrl: "http://127.0.0.1:8000",
  sessionId: workspace.session_id,
});

const conversations = await client.listConversations(workspace.project_id);
const response = await client.generate(workspace.project_id, conversationId, {
  message: "Summarize the supplied page.",
  taskType: "summarization",
  contextText: "User-approved source text.",
});
```

Build:

```powershell
Set-Location sdk-js
npm install
npm run build
npm test
```
