# LANTERN Privacy Policy

**Last updated: December 17, 2026**

This policy describes data handling by the LANTERN Microsoft Edge extension and its companion backend, based on the code in this repository. LANTERN does not operate one central hosted service: the extension connects to the backend URL that the user configures. The backend operator controls the server, database, and any provider credentials. Their hosting, access, backup, and retention practices may add to the handling described here.

## Data LANTERN handles

### Browser extension

The extension does not continuously read pages or run a persistent page script. When a user presses **Capture page**, or chooses tabs and then presses **Capture checked tabs**, it reads the selected page's title, URL, visible readable text, and selected text. The extension limits captured page text to 12,000 characters and selected text to 10,000 characters per page. Listing tabs requires a separate optional browser permission; page capture for selected tabs also requires access to those origins. Captured material is shown for review and editing in the extension.

The extension stores the backend URL and optional model name/version in Microsoft Edge session storage. It stores an anonymous workspace session ID and its project ID in Edge local storage so the same browser installation can reopen its conversations. The session ID is a random, server-issued capability: anyone who obtains it can access that workspace's saved data. It is not tied to an identity or user account. The extension does not store user login credentials or account tokens. Recent evaluation history is stored separately in Edge local storage and contains up to ten run IDs, event IDs, statuses, and completion timestamps; it does not contain the evaluated text. Users can clear this history in the extension. A one-time action passed from the popup to the side panel is held in session storage until the side panel consumes it.

The extension does not include an analytics or advertising SDK. Its requests go to the backend URL the user configures. Remote backend connections require HTTPS; plain HTTP is allowed for loopback development addresses such as `localhost` and `127.0.0.1`.

### Information sent to the LANTERN backend

When a user checks the review box and submits an evaluation, the extension sends the entered or selected input and output text, any entered context, project and model identifiers, and evaluation metadata to the configured backend, scoped by the anonymous session ID. If captured sources are included, the request also contains their text, title, capture time, source type, and URL; source URLs are stripped of query strings and fragments. A tab ID can be included in source metadata. The backend evaluates and stores submitted events and results. Evaluation submission does not itself call an AI provider.

When a user saves a conversation message, LANTERN sends that message to the backend for storage and does not call an AI provider. If the user checks **Include captured sources and notes**, the selected context is appended to the saved message.

When a user selects **Ask LANTERN**, the backend receives the typed prompt and, only if the context-sharing checkbox is selected, the selected captured page sources and notes. The AI request can also include earlier user and assistant messages from that conversation, within the server's configured context limit. LANTERN adds its task and safety instructions. Captured context is not included in an AI request when the checkbox is off. Generation is user-initiated; ordinary evaluation, conversation saving, and capability checks do not send content to the AI provider.

For successful generation, the backend stores the user's prompt, the returned assistant response, and message metadata. Metadata includes the selected task, shared source titles, URLs, capture times and included excerpts, whether context was truncated, provider/model labels, and provider-reported token counts when available. An interrupted or failed generation is not stored as a completed exchange; the extension reports that a cancelled generation has no partial response persisted.

The anonymous backend also stores saved Library titles, content, source URLs, tags, and metadata, plus per-session AI request and token usage totals. Other backend API and SDK uses can submit or import evaluation records, datasets, test cases, expected outputs, prior responses, context, arbitrary metadata, model labels, and timestamps. Imported JSON/JSONL dataset files are stored under the backend's configured artifacts directory, with a checksum and record count in the database. Historical Tavily search rows from older versions are not used by current routes; the migration retains those existing records.

### Accounts and anonymous workspaces

The current extension and backend do not require or provide user accounts, login, registration, OAuth, or identity-provider authentication. Creating a workspace sends a request to the configured backend, which generates a random session ID and a private project for that workspace. The session ID and project association are stored in the backend database; the session ID is stored in Edge local storage on the user's device. Requests for conversations, AI, evaluations, and Library items include this session ID so the backend can isolate the workspace's data. The session ID is a bearer-like capability and should be kept private. The backend applies an in-memory limit to workspace creation by client IP and rate/usage limits to AI requests. The application does not persist the IP address for these controls; web server, reverse proxy, or hosting-provider logs may separately record request data according to the operator's configuration.

Database schemas from earlier versions still contain legacy account and token tables to avoid dropping existing records. Current application routes and CLI commands do not use those records for sign-in or account access. The anonymous-workspace migration does not delete historical account records or old evaluation/conversation data.

Project keys remain available for server-to-server integration requests. The backend stores a key name, prefix, hash, project association, optional expiry, revocation time, and timestamps; the raw key is shown only when created. Project, dataset, registered model, and evaluation APIs also store their names, descriptions, identifiers, configuration, content, timestamps, and generated evaluation results as applicable.

## AI and other service providers

Groq is the only supported AI provider. The extension contains no Groq credential; the backend makes requests to Groq's API over HTTPS. When a user asks LANTERN to generate a response, the backend sends Groq the prompt, applicable conversation history, any context the user chose to share, and LANTERN's instructions. Groq returns generated text and may return token usage, which the backend records. The backend does not send evaluation submissions to Groq. Review sensitive material before asking for a generated response. Groq's processing and retention are governed by [Groq's privacy policy](https://groq.com/privacy-policy/) and applicable service terms; LANTERN does not control Groq's independent handling.

The backend rejects AI generation configuration that does not select Groq. There is no alternate provider or automatic fallback.

LANTERN does not use Tavily or another external web-search provider. The assistant can use only browser pages and tabs that the user explicitly captures, and content the user supplies. If a user asks for current web search without providing sources, the assistant should state that external search is unavailable rather than claim to have searched.

## Storage, access, and retention

The backend stores its records in the database selected by the operator. The default development configuration uses a local SQLite database; an operator can configure another database. Uploaded dataset artifacts are stored in the configured artifacts directory. Conversation records and messages are stored until deleted by an available delete operation or removed by the backend operator. Evaluation events, datasets, and other records may remain in the database or artifact directory until an operator deletes them. LANTERN does not define a general automatic retention period, provide automatic backup expiration, or guarantee deletion from backups or third-party systems.

The extension provides a delete action for individual conversations and their saved messages, a delete action for Library items through the backend API, and a control to clear local recent evaluation history. It has no control to delete an entire anonymous workspace, evaluation submissions, or AI usage totals. Anonymous workspace data has no automatic expiry or scheduled cleanup. Removing the extension clears its local storage under Edge's extension behavior but does not delete backend records. Dataset artifact files are managed separately from database rows, so database record deletion does not by itself establish that every corresponding file has been removed.

To request backend data deletion, contact the operator of the LANTERN server you use. For repository questions, contact the maintainers through [GitHub](https://github.com/zevkapilrc/LANTERN); do not post session IDs or private content in a public issue.

## Security and user choices

The extension does not ask users for account passwords or project API keys. Remote AI provider URLs must use HTTPS; the extension also requires HTTPS for remote backend URLs. The development exception is loopback HTTP. This repository does not establish encryption-at-rest guarantees, a security certification, or the security configuration of any deployment. Database access, backups, server logs, network termination, and administrator access depend on the backend operator.

Anonymous workspace routes require a valid session ID and scope stored data to the matching server-created project. Existing project-key routes remain for external integrations and are distinct from the extension's anonymous workspace flow. Other project, dataset, and evaluation CRUD routes are not protected by anonymous-session authorization in the current backend; the backend operator is responsible for restricting network access and configuring a deployment appropriate to its users and data.

Users control whether to capture a page, which tabs to read, what text to edit or submit, whether to include context in a conversation, whether to request AI generation, and whether to delete a conversation or clear local history. Users can revoke browser permissions or remove the extension in Edge settings. Removing the extension does not delete records already sent to a backend or provider.

Microsoft Edge and Microsoft Edge Add-ons may independently process information under Microsoft's terms and privacy statements. This policy covers LANTERN's handling, not Microsoft's browser, store, or update services. Microsoft requires Edge Add-ons policies to clearly describe extension data collection, use, disclosure, and user controls; see the [Microsoft Edge Add-ons developer policies](https://learn.microsoft.com/en-us/legal/microsoft-edge/extensions/developer-policies) and [publishing guidance](https://learn.microsoft.com/en-us/microsoft-edge/extensions/publish/publish-extension). A policy document does not certify a particular deployment or replace other store-submission requirements.

## Changes

This policy may be updated when LANTERN's data handling changes. The date at the top identifies the latest revision.
