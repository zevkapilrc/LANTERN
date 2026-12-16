# LANTERN Privacy Policy

**Last updated: December 17, 2026**

This policy describes data handling by the LANTERN Microsoft Edge extension and its companion backend, based on the code in this repository. LANTERN does not operate one central hosted service: the extension connects to the backend URL that the user configures. The backend operator controls the server, database, and any provider credentials. Their hosting, access, backup, and retention practices may add to the handling described here.

## Data LANTERN handles

### Browser extension

The extension does not continuously read pages or run a persistent page script. When a user presses **Capture page**, or chooses tabs and then presses **Capture checked tabs**, it reads the selected page's title, URL, visible readable text, and selected text. The extension limits captured page text to 12,000 characters and selected text to 10,000 characters per page. Listing tabs requires a separate optional browser permission; page capture for selected tabs also requires access to those origins. Captured material is shown for review and editing in the extension.

The extension stores the backend URL, project ID, project API key, and optional model name/version in Microsoft Edge session storage. Sign-in tokens and the signed-in user's ID, email address, and display name are also held in session storage. This data is intended to disappear when the browser session ends. Recent evaluation history is stored separately in Edge local storage and contains up to ten run IDs, event IDs, statuses, and completion timestamps; it does not contain the evaluated text. Users can clear this history in the extension. A one-time action passed from the popup to the side panel is held in session storage until the side panel consumes it.

The extension does not include an analytics or advertising SDK. Its requests go to the backend URL the user configures. Remote backend connections require HTTPS; plain HTTP is allowed for loopback development addresses such as `localhost` and `127.0.0.1`.

### Information sent to the LANTERN backend

When a user checks the review box and submits an evaluation, the extension sends the entered or selected input and output text, any entered context, project and model identifiers, and evaluation metadata to the configured backend. If captured sources are included, the request also contains their text, title, capture time, source type, and URL; source URLs are stripped of query strings and fragments. A tab ID can be included in source metadata. The backend evaluates and stores submitted events and results. The project-key evaluation workflow does not itself call an AI provider.

When a user saves a conversation message, LANTERN sends that message to the backend for storage and does not call an AI provider. If the user checks **Include captured sources and notes**, the selected context is appended to the saved message.

When a user selects **Ask LANTERN**, the backend receives the typed prompt and, only if the context-sharing checkbox is selected, the selected captured page sources and notes. The AI request can also include earlier user and assistant messages from that conversation, within the server's configured context limit. LANTERN adds its task and safety instructions. Captured context is not included in an AI request when the checkbox is off. Generation is user-initiated; ordinary evaluation, conversation saving, and capability checks do not send content to the AI provider.

For successful generation, the backend stores the user's prompt, the returned assistant response, and message metadata. Metadata includes the selected task, shared source titles, URLs, capture times and included excerpts, whether context was truncated, provider/model labels, and provider-reported token counts when available. An interrupted or failed generation is not stored as a completed exchange; the extension reports that a cancelled generation has no partial response persisted.

Other backend API and SDK uses can submit or import evaluation records, datasets, test cases, expected outputs, prior responses, context, arbitrary metadata, model labels, and timestamps. Imported JSON/JSONL dataset files are stored under the backend's configured artifacts directory, with a checksum and record count in the database. The backend also has authenticated Library endpoints that store user-provided titles, content, source URLs, tags, and metadata.

### Account and authentication information

LANTERN accounts are provisioned by a backend operator; the extension does not provide public registration, password reset, or email verification. The backend stores the account email address, display name, account timestamps, and a salted scrypt password hash. During sign-in, the email and password are submitted to the configured LANTERN backend over the browser authentication flow. The extension uses PKCE authorization and stores access and refresh tokens in Edge session storage. The backend stores hashes of those tokens, their type, family, creation and expiry times, and any revocation time—not the raw tokens.

The backend creates authorization request records containing the extension client ID, redirect URI, PKCE challenge, state, CSRF token hash, authorization code hash, associated account ID, and expiry/consumption timestamps. Authorization requests are valid for five minutes, but expired records may remain in the database. The backend's in-memory authentication rate limiter uses request IP addresses to limit attempts; the application does not persist those IP addresses in its database. Web server, reverse proxy, or hosting-provider logs may separately record request data according to the operator's configuration.

Project keys are used for evaluation integration requests. The backend stores a key name, prefix, hash, project association, optional expiry, revocation time, and timestamps; the raw key is shown only when created. Project, dataset, registered model, and evaluation APIs also store their names, descriptions, identifiers, configuration, content, timestamps, and generated evaluation results as applicable.

## AI and other service providers

The currently configured LANTERN instance selects **Groq** as its AI provider. The extension contains no Groq credential; the backend makes requests to Groq's API over HTTPS. When a user asks LANTERN to generate a response, the backend sends Groq the prompt, applicable conversation history, any context the user chose to share, and LANTERN's instructions. Groq returns generated text and may return token usage, which the backend records. The backend does not send evaluation submissions to Groq. Review sensitive material before asking for a generated response. Groq's processing and retention are governed by [Groq's privacy policy](https://groq.com/privacy-policy/) and applicable service terms; LANTERN does not control Groq's independent handling.

The source code also supports operator-selected Gemini, a remote OpenAI-compatible endpoint, or a loopback-only local endpoint. These are not active in the currently configured instance. A backend operator who changes provider configuration changes where generation prompts and context are sent. For a deployed backend, users should confirm its provider configuration with its operator. LANTERN does not automatically fall back to another provider.

The backend has an optional Tavily search API. If an operator configures Tavily and a user invokes the backend search endpoint, the search query, search depth, and requested result count are sent to Tavily. Returned titles, URLs, excerpts, scores, and publication dates are saved in search history in the LANTERN database. Ordinary assistant requests do not run a search. The Edge extension currently does not expose a live search workflow. Tavily's handling is subject to [Tavily's privacy policy](https://tavily.com/privacy).

## Storage, access, and retention

The backend stores its records in the database selected by the operator. The default development configuration uses a local SQLite database; an operator can configure another database. Uploaded dataset artifacts are stored in the configured artifacts directory. Conversation records and messages are stored until deleted by an available delete operation or removed by the backend operator. Evaluation events, datasets, and other records may remain in the database or artifact directory until an operator deletes them. LANTERN does not define a general automatic retention period, provide automatic backup expiration, or guarantee deletion from backups or third-party systems.

The extension provides a delete action for a conversation and its saved messages, a delete action for Library items through the backend API, and a control to clear local recent evaluation history. Sign-out asks the backend to revoke the token family and clears the extension's session token. The extension has no self-service account deletion. There is no general extension control to delete evaluation submissions, AI usage totals, or Tavily search history. Expired or revoked authentication records and authorization request records may remain in the database; expiry makes credentials unusable but the code does not run a scheduled database cleanup. Dataset artifact files are managed separately from database rows, so database record deletion does not by itself establish that every corresponding file has been removed.

To request account or backend data deletion, contact the operator of the LANTERN server you use. For repository questions, contact the maintainers through [GitHub](https://github.com/zevkapilrc/LANTERN); do not post passwords, tokens, or private content in a public issue.

## Security and user choices

Passwords and API credentials should be entered only for a backend the user trusts. The backend hashes account passwords and user/project tokens as described above. Remote AI provider URLs must use HTTPS; the extension also requires HTTPS for remote backend URLs. The development exception is loopback HTTP. This repository does not establish encryption-at-rest guarantees, a security certification, or the security configuration of any deployment. Database access, backups, server logs, network termination, and administrator access depend on the backend operator.

The first-party account token is required for owner-scoped conversation, assistant, research, and Library routes. Project, dataset, and evaluation CRUD routes are not protected by that first-party account authorization in the current backend; the separate event-submission integration routes use a project API key. The backend operator is responsible for restricting network access and configuring a deployment appropriate to its users and data.

Users control whether to capture a page, which tabs to read, what text to edit or submit, whether to include context in a conversation, whether to request AI generation, and whether to delete a conversation or clear local history. Users can revoke browser permissions or remove the extension in Edge settings. Removing the extension does not delete records already sent to a backend or provider.

Microsoft Edge and Microsoft Edge Add-ons may independently process information under Microsoft's terms and privacy statements. This policy covers LANTERN's handling, not Microsoft's browser, store, or update services. Microsoft requires Edge Add-ons policies to clearly describe extension data collection, use, disclosure, and user controls; see the [Microsoft Edge Add-ons developer policies](https://learn.microsoft.com/en-us/legal/microsoft-edge/extensions/developer-policies) and [publishing guidance](https://learn.microsoft.com/en-us/microsoft-edge/extensions/publish/publish-extension). A policy document does not certify a particular deployment or replace other store-submission requirements.

## Changes

This policy may be updated when LANTERN's data handling changes. The date at the top identifies the latest revision.
