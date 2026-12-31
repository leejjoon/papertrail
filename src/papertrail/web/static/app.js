import { json, loadDocument } from "./api.js";
import { createLayout, names, profiles } from "./layout.js";
import { reader, outline, library, search } from "./documents.js";
import { chat } from "./chat.js";
import { answers } from "./answers.js";
import { manuscript } from "./manuscript.js";
import { failure } from "./views.js";

function route(defaultMode) {
  const params = new URLSearchParams(location.hash.slice(1));
  const answer = params.get("answer");
  const requested = params.get("mode");
  const mode = Object.hasOwn(profiles, requested) ? requested : answer ? "verify" : defaultMode;
  const profile = profiles[mode];
  const doc = params.get("doc");
  const panel = params.get("panel") || (doc ? "reader" : answer ? "answers" :
    mode === "research" ? "library" : mode === "reader" ? "reader" : "answers");
  const state = {mode, panel, doc, node: params.get("node"), answer, collapsed: params.has("focus")};
  for (const side of ["start", "end"]) {
    const options = profile[side];
    state[side] = [panel, params.get(side), answer && "answers"].find(id => options.includes(id)) || options[0];
  }
  return state;
}

function url(state) {
  const params = new URLSearchParams();
  for (const key of ["answer", "doc", "node", "mode", "panel", "start", "end"]) {
    if (state[key]) params.set(key, state[key]);
  }
  if (state.collapsed) params.set("focus", "1");
  return "#" + params;
}

function start(corpus) {
  document.title = corpus.title || "Papertrail";
  document.querySelector("#corpusTitle").textContent = [corpus.glyph, corpus.title].filter(Boolean).join(" ");
  const defaultMode = corpus.ui?.preset || "research";
  const layout = createLayout(corpus.name, navigate);
  const view = reader(layout.hosts.reader);
  const finder = search(document.querySelector("#search"), openSource);
  const instances = {};
  const cited = {chat: [], answers: []};
  let state = route(defaultMode);
  let visible = [], tree, treeLoading = false, currentDoc, loadingId, lastAnswer;
  let revision = 0;
  const marks = () => instances.library?.mark(state.doc, new Set(cited[state.end || state.start]));
  const factories = {
    library: host => library(host, openSource),
    outline: host => outline(host, openSource),
    manuscript: host => manuscript(host, {openSource, preview}),
    chat: host => chat(host, {openSource, mark: ids => { cited.chat = ids; marks(); }}),
    answers: host => answers(host, {
      openSource, openAnswer: answer => navigate({answer, panel: "answers"}),
      mark: ids => { cited.answers = ids; marks(); },
    }),
  };

  function openSource({doc_id, node_id}) {
    navigate({doc: doc_id, node: node_id, panel: "reader"}, true);
  }

  // A preview stays beside the manuscript. Only explicit source jumps move focus
  // to the reader and put a return point in the browser history.
  function preview(source) {
    if (!visible.includes("manuscript")) return;
    state = {...state, panel: "manuscript", doc: source?.doc_id, node: source?.node_id};
    history.replaceState({}, "", url(state));
    view.back(null);
    if (visible.includes("reader")) showDocument(false);
  }

  function navigate(change, jump = false) {
    const previous = state;
    let next = {...state, ...change};
    if (change.mode) {
      if (change.mode === state.mode) return;
      const mode = profiles[change.mode];
      next = {...next, collapsed: false, start: mode.start[0], end: mode.end[0],
        panel: change.mode === "verify" ? "answers" : "reader"};
      if (change.mode === "reader") next.answer = null;
      if (next.answer && change.mode === "research") next.end = "answers";
    } else {
      for (const side of ["start", "end"]) {
        if (profiles[next.mode][side].includes(next.panel)) next[side] = next.panel;
      }
      if (["chat", "manuscript"].includes(change.panel)) next.answer = null;
    }
    const origin = document.activeElement.closest(".panel")?.id ||
      (document.activeElement.closest("#search") ? previous.start : previous.panel);
    if (change.collapsed !== undefined) {
      history.replaceState(history.state, "", url(next));
    } else if (url(next) !== url(previous)) {
      const focus = document.activeElement;
      const container = focus.closest(".panel, #search");
      const index = container ? [...container.querySelectorAll("button")].indexOf(focus) : -1;
      history.replaceState({...history.state, focus: container?.id, index,
        scroll: container?.scrollTop, top: visible.includes("reader") ? view.scrollTop : undefined}, "", url(previous));
      history.pushState({from: jump && names[origin]}, "", url(next));
    }
    state = next;
    render(jump);
  }

  async function loadTree() {
    if (treeLoading || tree) return;
    treeLoading = true;
    try {
      tree = await json("documents");
      instances.library?.render(tree);
      // A focused reader can start immediately without asking for a selection.
      if (!state.doc && state.mode !== "verify") selectFirst();
      marks();
    } catch {
      if (layout.hosts.library) failure(layout.hosts.library, "Cannot load library.", loadTree);
      if (!state.doc) view.empty("Cannot load the library.", loadTree);
    } finally { treeLoading = false; }
  }

  function selectFirst() {
    const docs = tree.children.flatMap(group => group.children || [group]);
    const first = docs.find(d => d.has_fulltext) || docs[0];
    if (!first) return view.empty("This collection has no documents.");
    state.doc = first.doc_id;
    history.replaceState(history.state, "", url(state));
    showDocument(false);
  }

  async function showDocument(focus, top) {
    const id = state.doc;
    const token = ++revision;
    if (!id) {
      currentDoc = null;
      loadingId = null;
      instances.outline?.render(null);
      view.empty(state.mode === "verify" ? "Open a citation to see its source." : "Loading library…");
      return;
    }
    if (currentDoc?.doc_id !== id) {
      currentDoc = null;
      loadingId = id;
      view.empty("Loading document…");
      instances.outline?.render(null);
      try {
        const doc = await loadDocument(id);
        if (token !== revision) return;
        currentDoc = doc;
        instances.outline?.render(doc);
      } catch {
        if (token === revision) view.empty("Cannot load this document.", () => showDocument(true));
        return;
      } finally {
        if (token === revision) loadingId = null;
      }
    }
    if (visible.includes("reader")) {
      view.show(currentDoc, state.node, focus);
      if (top != null) view.scrollTop = top;
    }
    instances.outline?.mark(state.node);
    marks();
  }

  function render(jump = false, restoring = false) {
    const previous = visible;
    visible = layout.display(state);
    finder.dismiss();
    view.back(history.state?.from && "Back to " + history.state.from);
    for (const id of visible) {
      // Panels are mounted once per page. A panel with no public methods
      // (e.g. Chat) still owns a live DOM, drafts and in-flight requests.
      if (id === "reader" || Object.hasOwn(instances, id)) continue;
      instances[id] = factories[id](layout.hosts[id]);
      if (id === "outline") instances.outline.render(currentDoc);
      if (id === "library" && tree) instances.library.render(tree);
    }
    if (visible.includes("answers") &&
        (lastAnswer !== state.answer || (!state.answer && !previous.includes("answers")))) {
      lastAnswer = state.answer;
      instances.answers.show(state.answer);
    }
    if (!state.doc && tree && state.mode !== "verify") selectFirst();
    else if (jump || restoring || !state.doc || (!currentDoc && loadingId !== state.doc)
             || !previous.includes("reader") && visible.includes("reader")) {
      showDocument(jump, restoring ? history.state?.top : undefined);
    }
    if (state.mode !== "verify" && (!state.doc || visible.includes("library"))) loadTree();
    instances.outline?.mark(state.node);
    marks();
  }

  window.onpopstate = () => {
    state = route(defaultMode);
    render(false, true);
    const {focus, index, scroll} = history.state || {};
    const panel = document.getElementById(focus);
    if (panel && focus === "search") {
      panel.querySelector("input").focus();
    } else if (panel) {
      panel.scrollTop = scroll || 0;
      panel.querySelectorAll("button")[index]?.focus({preventScroll: true});
    }
  };
  window.onresize = () => render();
  render();
}

json("corpus").catch(() => ({name: "default"})).then(start);
