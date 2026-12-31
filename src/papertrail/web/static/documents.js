import { json } from "./api.js";
import { button, el, failure, links, typeset } from "./views.js";

export function library(host, openSource) {
  const leaves = [];
  function branch(node, expand) {
    if (node.children) {
      const group = el("div", "group");
      const contents = el("div", "group-body");
      const heading = button(node.title, () => toggle(contents.hidden), "group-header");
      heading.append(el("small", "count", node.children.length));
      function toggle(open) {
        heading.setAttribute("aria-expanded", String(open));
        contents.hidden = !open;
      }
      toggle(expand);
      for (const child of node.children) contents.append(branch(child, false));
      group.append(heading, contents);
      return group;
    }
    const leaf = button(node.doc_name, () => openSource(node), "leaf");
    leaf.dataset.docId = node.doc_id;
    const detail = [node.year, !node.has_fulltext && "Metadata only"].filter(Boolean);
    if (detail.length) leaf.append(el("small", "", detail.join(" · ")));
    leaves.push(leaf);
    return leaf;
  }
  return {
    render(tree) {
      leaves.length = 0;
      host.replaceChildren(...tree.children.map((n, i) => branch(n, i === 0)));
      if (!leaves.length) host.append(el("p", "empty", "This collection has no documents."));
    },
    mark(doc, cited) {
      for (const leaf of leaves) {
        leaf.setAttribute("aria-current", String(leaf.dataset.docId === doc));
        leaf.classList.toggle("cited", cited.has(leaf.dataset.docId));
      }
    },
  };
}

export function outline(host, openSource) {
  function list(items, docId) {
    const ul = el("ul");
    for (const node of items) {
      const li = el("li");
      const go = button(node.title || node.node_id,
        () => openSource({doc_id: docId, node_id: node.node_id}), "heading");
      go.dataset.node = node.node_id;
      li.append(go);
      if (node.children?.length) li.append(list(node.children, docId));
      ul.append(li);
    }
    return ul;
  }
  return {
    render(doc) {
      host.replaceChildren(doc?.tree.length ? list(doc.tree, doc.doc_id) :
        el("p", "empty", doc ? "No headings in this document." : "Choose a document to see its contents."));
    },
    mark(node) {
      for (const item of host.querySelectorAll("[data-node]")) {
        item.setAttribute("aria-current", String(item.dataset.node === node));
      }
    },
  };
}

export function search(host, openSource) {
  const box = el("input");
  box.id = "searchBox";
  box.type = "search";
  box.placeholder = "Search documents";
  box.setAttribute("aria-label", box.placeholder);
  const hits = el("div", "hits");
  hits.id = "searchResults";
  hits.hidden = true;
  host.append(box, hits);
  let timer, controller;

  function dismiss() {
    clearTimeout(timer);
    controller?.abort();
    hits.hidden = true;
  }
  function searchNow() {
    dismiss();
    const query = box.value.trim();
    if (!query) return;
    controller = new AbortController();
    const {signal} = controller;
    timer = setTimeout(async () => {
      try {
        const data = await json(`search?q=${encodeURIComponent(query)}`, undefined, signal);
        if (signal.aborted) return;
        hits.replaceChildren();
        for (const hit of data.hits) {
          const row = button(hit.title || hit.doc_id, () => {
            openSource(hit);
            dismiss();
          }, "search-hit");
          row.append(el("small", "", hit.snippet.replaceAll("**", "")));
          hits.append(row);
        }
        if (!data.hits.length) hits.append(el("div", "empty", "No matching passages."));
      } catch {
        if (signal.aborted) return;
        failure(hits, "Search unavailable.", searchNow);
      }
      hits.hidden = false;
    }, 220);
  }
  box.oninput = searchNow;
  box.onfocus = searchNow;
  host.onkeydown = event => {
    if (event.key === "Escape") { box.focus(); dismiss(); }
    if (event.target === box && event.key === "ArrowDown") {
      event.preventDefault();
      hits.querySelector("button")?.focus();
    }
  };
  host.onfocusout = event => {
    if (!host.contains(event.relatedTarget)) dismiss();
  };
  return {dismiss};
}

export function reader(host) {
  const header = el("div", "doc-header");
  const title = el("h2");
  const meta = el("div", "meta");
  const back = button("← Back", () => history.back(), "back");
  const note = el("div", "warning");
  note.setAttribute("role", "status");
  const view = el("article", "doc");
  view.id = "docView";
  view.tabIndex = 0;
  header.append(back, title, meta, note);
  host.append(header, view);
  let current, selected, displayedNode;
  return {
    get scrollTop() { return view.scrollTop; },
    set scrollTop(value) { view.scrollTop = value; },
    back(label) {
      back.hidden = !label;
      back.textContent = "← " + (label || "Back");
    },
    empty(message, retry) {
      current = null;
      title.textContent = "";
      meta.replaceChildren();
      note.textContent = "";
      if (retry) failure(view, message, retry);
      else view.replaceChildren(el("p", "empty", message));
    },
    show(doc, node, focus) {
      // Revealing an existing panel isn't a new jump. Keep the reader's
      // position even if the user has scrolled past the last citation.
      if (!focus && doc === current && displayedNode === node) return;
      displayedNode = node;
      if (doc !== current) {
        title.textContent = doc.doc_name;
        const label = doc.reference_label || doc.author_year;
        meta.textContent = [label !== doc.doc_name && label, doc.journal].filter(Boolean).join(" · ");
        meta.append(links(doc));
        if (doc.has_fulltext) {
          const body = el("div", "prose");
          body.innerHTML = doc.html; // Sanitized by the document endpoint.
          view.replaceChildren(body);
          typeset(body);
        } else {
          view.replaceChildren(el("p", "empty", "Metadata only. No full text is available."));
        }
        view.scrollTop = 0;
        current = doc;
      }
      if (selected) selected.classList.remove("selected");
      selected = node && view.querySelector(`[data-node-id="${CSS.escape(node)}"]`);
      note.textContent = node && !selected ? "This passage could not be found." : "";
      if (selected) {
        selected.classList.add("selected");
        selected.tabIndex = -1;
        // Scroll only the reader. scrollIntoView also moves the outer viewport.
        const top = selected.getBoundingClientRect().top - view.getBoundingClientRect().top;
        view.scrollTop += top - 24;
      } else if (!node) view.scrollTop = 0;
      if (focus) (selected || view).focus({preventScroll: true});
    },
  };
}
