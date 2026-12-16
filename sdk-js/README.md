# LANTERN TypeScript SDK

The SDK calls only implemented LANTERN owner-scoped HTTP endpoints.

```typescript
import { LanternClient } from "@lantern/browser-intelligence-sdk";

const client = new LanternClient({
  baseUrl: "http://127.0.0.1:8000",
  accessToken: process.env.LANTERN_ACCESS_TOKEN ?? "",
});

const conversations = await client.listConversations(projectId);
const response = await client.generate(projectId, conversationId, {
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
