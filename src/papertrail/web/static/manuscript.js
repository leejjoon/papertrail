import { json } from "./api.js";
import { button, el, typeset } from "./views.js";

const decisions = {
  "": "Not reviewed", supports: "Supports", partial: "Partly supports",
  unsupported: "Does not support", unsure: "Unsure",
};
const present = value => typeof value === "string" && value.trim().length > 0;
const segment = value => present(value) && !/[\\/\x00-\x1f]/.test(value) && ![".", ".."].includes(value);

// Bind by occurrence, never by bibliography key or by the order of the rows.
function bind(data) {
  if (data?.format !== "papertrail.manuscript.v1" || !present(data.title) ||
      !Array.isArray(data.blocks) || !Array.isArray(data.citations)) throw Error();
  const rows = new Map();
  for (const row of data.citations) {
    if (!present(row.claim_id) || rows.has(row.claim_id) || !present(row.key) ||
        !present(row.verdict) || typeof row.explanation !== "string" ||
        (row.doc_id != null && !segment(row.doc_id)) ||
        (row.title != null && typeof row.title !== "string") ||
        (row.line != null && !Number.isInteger(row.line)) ||
        !Array.isArray(row.evidence) || row.evidence.some(q =>
          !row.doc_id || !segment(q.node_id) || !present(q.quote) || q.quote_ok === false ||
          (q.page != null && !Number.isInteger(q.page)) ||
          (q.section != null && typeof q.section !== "string")) ||
        typeof (row.decision ?? "") !== "string" || !Object.hasOwn(decisions, row.decision ?? "") ||
        typeof (row.note ?? "") !== "string" ||
        (row.numbers_not_in_paper != null && !(Array.isArray(row.numbers_not_in_paper) &&
          row.numbers_not_in_paper.every(n => typeof n === "string")))) throw Error();
    rows.set(row.claim_id, row);
  }
  const blocks = data.blocks.map(parts => parts.map(part => {
    if (typeof part === "string") return part;
    const row = rows.get(part.claim_id);
    if (!row) throw Error();
    rows.delete(part.claim_id);
    return row;
  }));
  if (rows.size) throw Error();
  return blocks;
}

function save(data) {
  const link = el("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"}));
  link.download = "manuscript-review.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

function normalized(text) {
  return text.normalize("NFKC").replace(/<[^>]+>/g, "").replace(/[*_`]/g, "")
    .replace(/\s+/g, " ").trim();
}

async function passage(host, row, quote, index, open, preview) {
  const source = {doc_id: row.doc_id, node_id: quote.node_id};
  const where = [quote.section, quote.page && "p. " + quote.page].filter(Boolean).join(" · ");
  const card = button("Passage " + (index + 1) + (where ? " · " + where : ""),
    () => open(source), "passage");
  const status = el("small", "", "Checking this corpus…");
  card.disabled = true;
  card.append(el("span", "", quote.quote), status);
  host.append(card);
  try {
    const block = await json(`documents/${encodeURIComponent(row.doc_id)}/sections/${encodeURIComponent(quote.node_id)}`);
    if (block.node_id !== quote.node_id || !block.text) throw Error();
    const needle = normalized(quote.quote);
    card.disabled = false;
    if (needle && normalized(block.text).includes(needle)) {
      status.textContent = "Open matching passage →";
      if (index === 0 && card.isConnected) preview(source);
    } else {
      status.className = "warning";
      status.textContent = "Quote differs from this corpus. Inspect the current passage →";
    }
  } catch {
    status.className = "warning";
    status.textContent = "Passage unavailable in this corpus.";
  }
}

// Render only plain text and a small subset of TeX formatting. Keep unknown commands visible.
function appendText(parent, text) {
  const pieces = text.split(/\\(?:sub)*section\*?\{([^{}]+)\}/g);
  pieces.forEach((piece, i) => {
    if (i % 2) parent.append(el("strong", "draft-heading", piece));
    else parent.append(piece.replace(/\\(?:emph|textit|textbf)\{([^{}]+)\}/g, "$1")
      .replace(/\\label\{[^{}]*\}/g, "").replace(/~/g, " "));
  });
}

export function manuscript(host, {openSource, preview}) {
  const file = el("input");
  file.type = "file";
  file.accept = ".json";
  file.hidden = true;
  const pick = button("Open manuscript", () => file.click());
  const download = button("Save review", () => { save(data); dirty = false; });
  download.hidden = true;
  const toggle = button("Read draft", () => {
    showDetail(detail.hidden);
    if (!detail.hidden) active.scrollIntoView({block: "center"});
  });
  toggle.hidden = true;
  const progress = el("small");
  const status = el("div", "warning");
  status.setAttribute("role", "alert");
  const bar = el("div", "row");
  bar.append(pick, download, toggle, progress);
  const draft = el("article", "draft");
  draft.append(el("h3", "", "Review a manuscript"), el("p", "",
    "Open a Paper Orchestra export or a saved review. Choose a citation to compare its claim with the cited paper."),
    el("small", "", "The file stays in this tab. Save your review before closing or switching files."));
  const detail = el("section", "assessment");
  detail.hidden = true;
  detail.setAttribute("aria-label", "Citation review");
  host.append(file, bar, status, draft, detail);
  let data, entries, active, dirty = false;

  window.addEventListener("beforeunload", event => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  function showDetail(show) {
    detail.hidden = !show;
    toggle.textContent = show ? "Read draft" : "Show review";
    toggle.setAttribute("aria-expanded", String(show));
  }

  function count() {
    const done = entries.filter(entry => entry.row.decision).length;
    progress.textContent = `${done}/${entries.length} reviewed`;
  }

  function select(index) {
    const {row, chip} = entries[index];
    active?.removeAttribute("aria-current");
    active = chip;
    chip.setAttribute("aria-current", "true");
    showDetail(true);
    chip.scrollIntoView({block: "center"});
    preview(null);
    const prev = button("Previous", () => select(index - 1));
    const next = button("Next", () => select(index + 1));
    prev.disabled = index === 0;
    next.disabled = index === entries.length - 1;
    const nav = el("div", "row");
    nav.append(prev, el("strong", "", `${index + 1} of ${entries.length}`), next);
    const summary = el("p", "", row.explanation || "No explanation available.");
    const source = [row.key, row.title || row.doc_id, row.line && "line " + row.line].filter(Boolean);
    const label = el("small", "", "Generator assessment · " + row.verdict.replaceAll("_", " "));
    detail.replaceChildren(nav, el("strong", "source-title", source.join(" · ")), label, summary);
    if (row.numbers_not_in_paper?.length) detail.append(el("p", "warning",
      "Numbers flagged for review — " + row.numbers_not_in_paper.join(", ")));
    if (!row.evidence.length) detail.append(el("p", "warning", "No verified passages available."));
    let opened = false;
    const open = source => { opened = true; openSource(source); };
    row.evidence.forEach((quote, i) => passage(detail, row, quote, i, open, source => {
      if (!opened) preview(source);
    }));
    const choice = el("select");
    choice.setAttribute("aria-label", "Your assessment");
    for (const [value, text] of Object.entries(decisions)) choice.add(new Option(text, value));
    choice.value = row.decision || "";
    const note = el("textarea");
    note.placeholder = "Reviewer note";
    note.setAttribute("aria-label", note.placeholder);
    note.value = row.note || "";
    choice.onchange = () => {
      dirty = true;
      row.decision = choice.value;
      chip.classList.toggle("reviewed", !!row.decision);
      count();
    };
    note.oninput = () => { dirty = true; row.note = note.value; };
    detail.append(el("small", "", "Your assessment"), choice, note);
    detail.scrollTop = 0;
    typeset(summary);
  }

  file.onchange = async () => {
    const selected = file.files[0];
    file.value = "";
    if (!selected || (dirty && !confirm("Discard unsaved review changes?"))) return;
    let input, blocks;
    try {
      input = JSON.parse(await selected.text());
      blocks = bind(input);
    } catch {
      status.textContent = "Cannot open file. Check the manuscript format and citation IDs.";
      return;
    }
    data = input;
    dirty = false;
    entries = [];
    status.textContent = "";
    active = null;
    detail.hidden = true;
    detail.replaceChildren();
    draft.replaceChildren(el("h3", "", data.title));
    for (const parts of blocks) {
      const p = el("p");
      for (const row of parts) {
        if (typeof row === "string") {
          appendText(p, row);
          continue;
        }
        const index = entries.length;
        const chip = button("[" + row.key + "]", () => select(index), "inline-cite");
        chip.classList.toggle("reviewed", !!row.decision);
        entries.push({row, chip});
        p.append(chip);
      }
      draft.append(p);
    }
    download.hidden = false;
    toggle.hidden = !entries.length;
    count();
    typeset(draft);
    if (entries.length) select(0);
    else {
      preview(null);
      progress.textContent = "No citations";
    }
  };
}
