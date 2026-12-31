# A composable Papertrail reader

> This review describes the original implementation at `0b792ff`. The new
> [workspace guide](../USERS_GUIDE.md#9-serving-the-web-app) covers the shipped
> controls and configuration. The source line numbers below refer to that earlier revision.

**Recommendation.** Make opening a source the one interaction every workspace shares. Give each panel a place to render and a small set of actions it can request. Let a workspace choose which panels to mount, where they go, and what to show first. Preserve the Python package, the FastAPI routes and the existing research workflow during the change.

The first milestone is deliberately small. Open a single EPUB with its contents alongside it, make no conversation or agent requests, and still let the same reader open an exact citation from a saved answer. That proves the UI is composable in a way that splitting a file alone cannot.

[Try the standalone design study](composable-ui-demo.html). Choose **Verify citations**, click each `[1]`, and switch to **Reader**. The two citations have different destinations and the selected passage survives the switch. On a phone, use **Back to Evidence** to restore the originating control. This illustration uses fictional notes and saved answers. It demonstrates layout and navigation only. The production app has not changed.

## Where the design already works

I reviewed commit `0b792ff`. The active browser code is [web/static/index.html](../src/papertrail/web/static/index.html) (line numbers below), served by [create_app](../src/papertrail/web/app.py#L36). The older [webapp entry point](../webapp/app/main.py) forwards to the package. The historical [web spec](spec/03_webapp.md) describes some behavior the current browser does not implement, including document deep links.

| Journey | What happens today | What to preserve |
|---|---|---|
| Find a source | The [registry](../src/papertrail/core/registry.py#L161) groups metadata by a configured facet. A document can appear in several branches. Search separately returns ranked node hits. | One selection per document ID, reflected in every branch. Metadata-only entries remain discoverable. |
| Read | The browser fetches the full document on demand. The [server](../src/papertrail/web/app.py#L103) supplies HTML, outline, label and links. The browser typesets math, scrolls only the reader and briefly highlights a node. | Keep the title fixed, preserve the renderer’s node and caption anchors, and avoid moving ancestor panels. A click normally needs no extra section request. |
| Ask or verify | Chat receives progress and a terminal event over a streaming POST. Stored messages and published answers both feed `renderResult`. [Validation](../src/papertrail/core/citations.py#L97) associates citation numbers with exact sources within each result. | One renderer for cited prose, one validator in Python, support for old reference fields, and literal markers inside code and links. |

## Findings in priority order

I ran the packaged app against an isolated copy of three Marker fixtures and used headless Chromium. The checks covered six viewport widths from 360 to 1366 px. I blocked external math assets for these checks. I used real local document, search and saved-answer APIs, and controlled browser responses for timing and failure cases. The findings do not establish production-scale performance, live model behavior or math fidelity.

### 1. A valid answer can send the reader to the wrong source

**Reproduced.** I submitted two results through the strict answer endpoint. The first cited `simple/0002` as `[1]`, the second cited `listgroup_br/0003` as `[1]`. Both tooltips named the second source and both clicks finished on its paragraph. The first click can trigger two navigations.

[Lines 662–717](../src/papertrail/web/static/index.html#L662) append each result, then bind **all** chips and reference buttons in the parent. [Messages](../src/papertrail/web/static/index.html#L760) and [saved answers](../src/papertrail/web/static/index.html#L869) reuse that parent. The second pass binds another handler to the first result. Create a root per result and resolve IDs only inside it. Bind the destination directly to each control. Show the result label and payload warnings in both hosts. Render an unresolved marker as annotated text, without a dead button. Derive tree badges from the currently displayed answer or thread. Today `citedDocIds()` reads only chat history.

### 2. A reply can appear in a different conversation

**Reproduced with a delayed stream.** I sent a question in A, selected B, and then delivered A’s terminal event. B displayed its own history followed by A’s reply. This was a browser display error. The [server](../src/papertrail/web/agent_chat.py#L369) saves against the original request’s conversation ID.

[Lines 741–838](../src/papertrail/web/static/index.html#L741) use one messages array, busy flag and progress element. Capture the thread ID and a request token on send. Apply history, steps, errors, completion and focus to their owner. Reconcile with stored messages by answer ID when revisiting a thread. Keep unsent or failed text recoverable. On a fresh corpus, Send currently looks usable but returns silently without a selected conversation. Offer an explicit start action or create the thread on first send.

### 3. Unrelated requests and stale responses control navigation

- **Reproduced.** Aborting the conversations request prevented an existing answer link from opening. [Boot](../src/papertrail/web/static/index.html#L970) waits for conversations before processing the hash. Resolve the route first and let optional panels load independently with local retry controls.
- **Reproduced.** I delayed a document load, then selected a search hit in that same document. No node flashed. [The active ID changes before rendering](../src/papertrail/web/static/index.html#L581), so the second jump targets a loading placeholder. Retain the latest requested node until content is mounted. A simulated JSON 404 also became a cached, blank, metadata-only document even after retry. Check HTTP status and shape before caching. Distinguish pending, missing, failed and genuine stub states.
- **Reproduced.** Returning to All answers or Chat left the old `#answer` in the URL. Search opened the right paragraph without changing the URL. [Lines 858–912](../src/papertrail/web/static/index.html#L858) mix tab changes, network calls and history. A pending search can also reopen after dismissal because only its timer is canceled. Make one navigation controller own history and reject stale responses.

### 4. Layout and controls assume a desktop research session

At 1366 px the sample showed a usable reader beside a split sidebar. At 821 px the library had 90 px for 149 px of content. At 390 × 844 the header measured 529 px wide, the outline obscured the tree and messages had 12 px of height. At 360 px the search popup began 78 px beyond the left edge. The [media rule](../src/papertrail/web/static/index.html#L206) stacks several independent scroll areas inside a fixed viewport.

Tree headers, leaves, answer rows and search hits use clickable divs. The tested tree controls and answer row were outside keyboard tab order. Use native disclosure buttons and links to sources, named form controls, visible focus and an announced progress region. Give resize handles keyboard controls and a reset action. Constrain stored widths when the container changes. Respect reduced motion when moving to a source.

### 5. Reuse needs explicit data and rendering boundaries

These are source review observations.

- [Corpus metadata](../src/papertrail/web/app.py#L75) already includes facets and navigation. Boot uses only title and glyph. The fixed “Papers” labels, compulsory year suffix and persistent agent controls fit an EPUB poorly. Use neutral defaults and optional labels. Omit missing metadata and duplicate titles. Facet **filtering** needs an API change. The [web search](../src/papertrail/core/search.py#L33) does not yet accept the filters available to MCP.
- [Search](../src/papertrail/web/static/index.html#L896) inserts snippets as HTML. Searching for `bold` displayed literal `****bold****`. Return text and highlight ranges or structured spans. Build highlights with text nodes and `mark`. Apply a consistent link policy to answer Markdown and external links. Give [document HTML](../src/papertrail/core/renderer.py#L50) one reviewed sanitization boundary that preserves math, figures, tables, captions and node attributes. Keep app controls outside imported content.
- The server prefixes figure URLs, but browser fetches and the HTTP answer URL start at the origin root. Centralize path construction and test deployment under a prefix. Preserve [MCP links](../src/papertrail/mcp/server.py#L415) using the configured public base. The existing wiki endpoint returns Markdown only. A future cited wiki panel needs sidecar citations before it can reuse the answer renderer faithfully.

## Proposed workspaces

| Preset | Wide layout | First action on a compact screen | Data it can skip |
|---|---|---|---|
| **Research** for a collection such as WASP-12b | Library and outline tabs · reader · chat and answers tabs | Browse or search, then read. Return to the same filter, expansion and scroll position. | Defer inactive tab content. Fetch agent details when chat opens. |
| **Reader** for a book, single PDF or draft | Collapsible outline · centered reader with a comfortable line length | Open the sole document directly. Contents and search are on demand. For several documents, offer a picker. | No agent, conversation, message or answer calls during normal reading. |
| **Verify citations** for a published answer | Answer and references · reader | Read the claim, tap a citation, then return to the same claim with focus restored. | No conversation history, model or full collection tree required to open an answer. |

Start with these named presets. Keep the existing layout as the fallback while rolling out Research. A profile defines a default arrangement, not permission to access data. A deployment that needs read-only access must enforce that on the server. A shared answer link should open Verify even when the usual preference is Reader, provided the answer is available.

### Smallest useful design

Use native browser modules and CSS packaged with the existing wheel. [The app](../src/papertrail/web/app.py#L234) currently returns one HTML string and mounts corpus images under `/assets`. Serve package files separately under `/ui/`, with the same mount prefix as the API. Test from an installed wheel as well as editable mode. This keeps `pip install` and `papertrail serve` sufficient. Revisit a framework if state synchronization becomes costly after the first two presets work.

| Owner | Responsibility | Boundary |
|---|---|---|
| Shell | Resolve the preset, mount panels, manage breakpoints, focus return and split sizes | Knows layout and registered panel names. Never parses chat events or document HTML. |
| Navigation | Resolve a source, answer or thread, own history and remember the origin | One action such as `openSource({docId, nodeId}, origin)` for tree, outline, search, references and chips. Preserve node IDs as strings, including leading zeros. |
| Data services | API base, status checks, request lifetime, cache and stream decoding | Share in-flight document loads. Cache successful responses by corpus and document, bound the cache, and invalidate it on refresh. Key conversation state by thread and request. |
| Panels | Library, Outline, Reader, Search, Chat and Answers each mount into a supplied root | Read only required state, dispatch actions and return cleanup for listeners, timers and subscriptions. Never query a sibling’s DOM. |
| Shared views | Cited result, reference list, source metadata, empty and error states | Render supplied data and callbacks. Keep result numbers local. No direct fetching, global IDs or layout assumptions. |

**Example composition.** These are proposed internal definitions. A corpus author could select one by adding an optional `ui.preset: reader` setting exposed through `/api/corpus`. Existing corpora need no edits. Keep panel registration in code and validate configured names. Add per-panel overrides only after a real workflow needs one.

```js
const workspaces = {
  research: { start: ["library", "outline"], main: "reader", end: ["chat", "answers"] },
  reader:   { start: ["outline"],            main: "reader", end: [] },
  verify:   { start: ["answers"],            main: "reader", end: [] }
};
```

An array becomes a tab group when it has several members. Empty regions and their splitters disappear. Search opens from the shell in Research and Reader. A panel can be absent without any hidden DOM or background requests. Start with a single reader instance per workspace. If comparison becomes a priority, give each reader its own selection and scope [generated anchor IDs](../src/papertrail/core/renderer.py#L29) by instance before mounting two documents that both contain `0002`.

**Navigation contract.** Parse existing `#answer=<id>` links and support `#doc=<id>&node=0002` plus a combined answer and source route. Encode URL parameters and handle Back, Forward, reload and direct entry. Store the originating result index, focus key and scroll position in history state. Do not put questions or answer text in URLs. After a jump, keep a visible selected passage and offer a return action. If a target no longer resolves, explain which source is unavailable and keep the answer visible.

**Responsive behavior.** Choose the arrangement from available panel space. At wide sizes allow all three regions. When the reader would become too narrow, collapse the library into a drawer first. When two regions no longer fit, show one at a time with named panel controls. Preserve drafts, selection, expanded branches and scroll offsets across layout changes. Store dimensions by workspace and corpus, clamp on restore, and allow reset. Keep active streams in the conversation service so moving a panel never resends a question.

## Delivery sequence and acceptance checks

| Change | Work | Ready when |
|---|---|---|
| **1. Repair source and thread ownership** | Add browser regression cases against the current page. Scope citation handlers, bind streams to their originating thread and guard late responses. | Two results reusing `[1]` navigate exactly once each to different nodes via both chips and references. Switching A → B during a reply never renders A in B. Failed loads can be retried. |
| **2. Extract one complete reading path** | Package modules, introduce the API client and navigation controller, and extract Reader, Outline and the shared result view. Keep the old shell as a caller. | A second request for the same loading document honors the latest node. A direct answer opens with conversations offline. Back, refresh, prefix hosting and the wheel install work. |
| **3. Ship Reader alongside the current default** | Add preset selection, responsive shell and accessible controls. Use the existing single-document configuration and a multi-document fixture. | The same Reader runs with and without Chat. A network trace shows zero agent or conversation requests in Reader. At phone width and 200% zoom, users can search, open a passage and return using the keyboard. |
| **4. Move Research and Verify onto shared panels** | Extract Library, Search, Chat and Answers. Show active evidence badges, source warnings and progress consistently. Add Verify for incoming answer links. | All three presets use the same source action and result renderer. Changing preset retains the selected passage. Hidden panels cause no duplicate requests or listeners. The old page can be retired after parity. |
| **5. Expand only where needed** | Prioritize filters for large collections, sidecar-backed wiki reading or a second reader based on actual demand. | A new arrangement using existing panels changes only the preset and its tests. A genuinely new panel registers once and can work without Chat. |

**Test strategy.** Keep the [live HTTP smoke tests](../tests/test_live_smoke.py) and Python renderer, citation, EPUB and agent tests. Add an opt-in browser suite with a temporary indexed corpus and controlled streaming responses. Make its CI job fail if the server never starts. Cover empty and metadata-only documents, repeated facet membership, long titles, null years, nested captions, equations and legacy references. Include narrow widths, the current 820/821 px boundary, keyboard-only navigation, reduced motion and an unavailable math CDN. Measure initial requests, document cache growth and long-thread rendering on a representative collection before adding virtualization.

**Decision after the first release.** Try composing an answer beside a document with the collection and agent services unavailable. If it takes a new copy of the reader, a hidden chat panel or changes to the citation resolver, the boundaries still need work.
