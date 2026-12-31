import { el, button, typeset, links } from "./views.js";

function escapeHtml(s) {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const STASH_MARK = "\uE000"; // a Unicode Private-Use-Area codepoint (via a
                              // JS escape sequence, not a raw byte in this file)
                              // that will never appear in real prose or in
                              // escapeHtml output. The original " (\d+) "
                              // placeholder (plain digits between spaces) collided
                              // with any number already in the text (e.g. the
                              // model wrote "± 2 ms" -> stash[2] was unset ->
                              // rendered as the literal string "undefined")
function renderInline(src) {
  let text = escapeHtml(src);
  const stash = [];
  const keep = (html) => { stash.push(html); return `${STASH_MARK}${stash.length - 1}${STASH_MARK}`; };
  text = text.replace(/`([^`]+)`/g, (_, c) => keep(`<code>${c}</code>`));
  text = text.replace(/\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^)\s]+)\)/g,
    (_, t, u) => /^https?:\/\//i.test(u) ? keep(`<a href="${u}" target="_blank" rel="noopener">${t}</a>`) : t);
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  text = text.replace(new RegExp(`${STASH_MARK}(\\d+)${STASH_MARK}`, "g"), (_, i) => stash[Number(i)]);
  return text;
}
function renderMarkdown(src) {
  const blocks = (src || "").split(/\n{2,}/);
  const out = [];
  for (const raw of blocks) {
    const block = raw.trim();
    if (!block) continue;
    const h = block.match(/^(#{1,4})\s+(.*)$/);
    if (h) { out.push(`<h${h[1].length}>${renderInline(h[2])}</h${h[1].length}>`); continue; }
    const lines = block.split("\n");
    if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
      out.push("<ul>" + lines.map((l) => `<li>${renderInline(l.replace(/^\s*[-*]\s+/, ""))}</li>`).join("") + "</ul>");
      continue;
    }
    out.push(`<p>${renderInline(block.replace(/\n/g, " "))}</p>`);
  }
  return out.join("\n");
}

/* ---------------------------------------------------------------------------
 * Citation chips — identical mechanics to multi_doc_navigator: walk text
 * nodes, skip anything under CODE/PRE/A/BUTTON, replace [n] with a button.
 * ------------------------------------------------------------------------- */
function injectChips(container) {
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      for (let p = node.parentElement; p && p !== container; p = p.parentElement) {
        if (["CODE", "PRE", "A", "BUTTON"].includes(p.tagName)) return NodeFilter.FILTER_REJECT;
      }
      return /\[\d+\]/.test(node.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    },
  });
  const targets = [];
  while (walker.nextNode()) targets.push(walker.currentNode);
  for (const node of targets) {
    const frag = document.createDocumentFragment();
    const s = node.nodeValue;
    const re = /\[(\d+)\]/g;
    let last = 0, m;
    while ((m = re.exec(s))) {
      if (m.index > last) frag.appendChild(document.createTextNode(s.slice(last, m.index)));
      const btn = document.createElement("button");
      btn.className = "chip";
      btn.dataset.citationId = m[1];
      btn.textContent = `[${m[1]}]`;
      frag.appendChild(btn);
      last = m.index + m[0].length;
    }
    if (last < s.length) frag.appendChild(document.createTextNode(s.slice(last)));
    node.parentNode.replaceChild(frag, node);
  }
}

// Citation numbers are local to a single result, even within one message.
function resultView(result, openSource, showLabel) {
  const section = el("section", "result");
  if (showLabel && result.label) section.append(el("h3", "", result.label));
  const answer = el("div", "answer");
  answer.innerHTML = renderMarkdown(result.answer);
  injectChips(answer);
  section.append(answer);
  const citations = new Map();
  for (const cite of result.citations || []) citations.set(String(cite.id), cite);
  for (const chip of answer.querySelectorAll(".chip")) {
    const cite = citations.get(chip.dataset.citationId);
    if (!cite) {
      chip.replaceWith(el("span", "warning", chip.textContent + " (source unavailable)"));
      continue;
    }
    chip.title = [cite.doc_name || cite.doc_id, cite.section_title].filter(Boolean).join(" · ");
    chip.setAttribute("aria-label", "Open source " + chip.textContent + " " + chip.title);
    chip.onclick = () => openSource(cite);
  }
  typeset(answer);
  if (citations.size) section.append(el("h4", "eyebrow", "References"));
  for (const cite of citations.values()) {
    const row = el("div", "reference");
    const label = cite.reference_label || cite.author_year;
    const title = [...new Set([label, cite.doc_name, cite.journal].filter(Boolean))].join(" · ");
    const nav = button("[" + cite.id + "] " + (title || cite.doc_id), () => openSource(cite), "ref-nav");
    if (cite.section_title) nav.append(el("small", "", cite.section_title));
    row.append(nav, links(cite));
    section.append(row);
  }
  return section;
}

export function renderPayload(host, payload, openSource) {
  const results = payload.results || [];
  for (const result of results) host.append(resultView(result, openSource, results.length > 1));
  for (const warning of payload.warnings || []) host.append(el("p", "warning", warning));
}

export function citedIds(payload) {
  return (payload.results || []).flatMap(r => (r.citations || []).map(c => c.doc_id));
}
