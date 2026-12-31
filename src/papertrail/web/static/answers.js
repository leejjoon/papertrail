import { json } from "./api.js";
import { el, button, failure } from "./views.js";
import { renderPayload, citedIds } from "./results.js";

export function answers(host, {openSource, openAnswer, mark}) {
  let version = 0;
  async function show(id) {
    const token = ++version;
    mark([]);
    const body = el("div");
    host.replaceChildren();
    if (id) host.append(button("← All answers", () => openAnswer(null), "back"));
    host.append(body);
    body.textContent = "Loading…";
    try {
      const data = await json(id ? `answers/${encodeURIComponent(id)}` : "answers");
      if (token !== version) return;
      body.replaceChildren();
      if (id) {
        const title = data.title || data.payload.results?.[0]?.question;
        if (title) body.append(el("h2", "", title));
        renderPayload(body, data.payload, openSource);
        mark(citedIds(data.payload));
      } else {
        if (!data.length) body.append(el("p", "empty", "Saved answers will appear here."));
        for (const item of data) {
          const row = button(item.title || item.id, () => openAnswer(item.id), "answer-row");
          row.prepend(el("small", "eyebrow", item.kind === "chat_message" ? "Chat" : "Published"));
          body.append(row);
        }
      }
    } catch {
      if (token === version) failure(body, "Cannot load saved answers.", () => show(id));
    }
  }
  return {show};
}
