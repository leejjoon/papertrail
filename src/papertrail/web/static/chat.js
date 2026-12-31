import { json, streamChat } from "./api.js";
import { button, el, failure, preference } from "./views.js";
import { citedIds, renderPayload } from "./results.js";

function agentPicker(host) {
  const select = el("select");
  select.id = "agentSelect";
  select.setAttribute("aria-label", "Research agent");
  const details = el("details", "status");
  const summary = el("summary");
  const description = el("div");
  details.append(summary, description);
  host.append(select, details);
  const key = "papertrail.agentBackend";
  let health, version = 0;
  function describe() {
    const agent = health.agent_backends?.[select.value] || health.agent;
    const label = agent.label || agent.backend;
    summary.textContent = label + " · " + agent.status.replaceAll("_", " ");
    description.textContent = [agent.model, agent.auth, health.corpus,
      health.doc_count + " documents"].filter(Boolean).join(" · ");
  }
  select.onchange = () => {
    preference(key, select.value);
    describe();
  };
  async function refresh() {
    const token = ++version;
    try {
      const data = await json("health");
      if (token !== version) return;
      health = data;
      const options = Object.entries(data.agent_backends || {});
      const saved = select.value || preference(key);
      select.replaceChildren();
      for (const [id, backend] of options) {
        const option = new Option(backend.label || id, id);
        option.disabled = !backend.installed;
        select.add(option);
      }
      select.hidden = !options.length;
      const selected = [saved, data.default_backend, ...Object.keys(data.agent_backends || {})]
        .find(id => data.agent_backends?.[id]?.installed);
      if (selected) select.value = selected;
      describe();
    } catch {
      if (token === version) summary.textContent = "Agent status unavailable";
    }
  }
  return {refresh, selected: () => select.value || undefined};
}

export function chat(host, {openSource, mark}) {
  const bar = el("div", "row");
  const select = el("select");
  select.id = "convoSelect";
  select.setAttribute("aria-label", "Conversation");
  const create = button("+ New", () => {
    const name = prompt("Name this conversation", "New conversation");
    if (name !== null) createThread(name);
  });
  bar.append(select, create);
  const messages = el("div", "messages");
  messages.id = "messages";
  const status = el("div", "step");
  status.setAttribute("role", "status");
  const composer = el("form", "composer");
  const input = el("textarea");
  input.id = "chatInput";
  input.rows = 3;
  input.placeholder = "Ask about your documents…";
  input.setAttribute("aria-label", "Question");
  const controls = el("div", "row");
  const agent = agentPicker(controls);
  const send = el("button", "primary", "Send ↑");
  send.id = "sendBtn";
  controls.append(send);
  composer.append(input, controls);
  host.append(bar, messages, status, composer);

  // Each request closes over its own thread. A hidden thread can finish
  // without modifying the visible transcript, draft, status or focus.
  const threads = new Map();
  let active;
  let creating = false;
  function sync() {
    const blocked = !active || active.busy || !active.messages || creating;
    input.disabled = blocked;
    send.disabled = blocked || !input.value.trim();
    select.disabled = creating || !threads.size;
    create.disabled = creating;
    status.textContent = active?.status || "";
  }
  function paint(thread) {
    if (active !== thread) return;
    input.value = thread.draft;
    messages.replaceChildren();
    if (thread.error) {
      failure(messages, "Cannot load this conversation.", () => choose(thread.id));
    } else if (!thread.messages) {
      messages.textContent = "Loading conversation…";
    } else if (!thread.messages.length) {
      const hint = el("div", "hint");
      hint.append(el("span", "spark", "✧"), el("h3", "", "Ask a question"),
        el("p", "", "Follow the numbered citations in a reply to read the original passages."));
      messages.append(hint);
    } else {
      for (const message of thread.messages) {
        const div = el("div", "msg " + message.role);
        if (message.role === "user") div.textContent = message.text;
        else if (message.payload) renderPayload(div, message.payload, openSource);
        messages.append(div);
      }
    }
    mark((thread.messages || []).flatMap(m => m.payload ? citedIds(m.payload) : []));
    messages.scrollTop = messages.scrollHeight;
    sync();
  }

  async function choose(id) {
    const thread = threads.get(id);
    active = thread;
    select.value = id;
    thread.error = false;
    paint(thread);
    if (thread.messages || thread.loading) return;
    thread.loading = true;
    try {
      thread.messages = await json(`conversations/${id}/messages`);
    } catch { thread.error = true; }
    finally { thread.loading = false; }
    paint(thread);
  }
  function add({id, name}, messages) {
    select.add(new Option(name, id));
    threads.set(id, {id, messages, draft: "", status: ""});
  }
  async function createThread(name) {
    creating = true;
    sync();
    try {
      const info = await json("conversations", {name});
      const draft = active?.id === 0 ? active.draft : "";
      if (!threads.size) select.replaceChildren();
      add(info, []);
      threads.get(info.id).draft = draft;
      await choose(info.id);
      return active;
    } catch {
      status.textContent = "Could not create a conversation. Try again.";
      if (active) active.status = status.textContent;
    } finally {
      creating = false;
      sync();
    }
  }
  select.onchange = () => choose(Number(select.value));
  input.oninput = () => { active.draft = input.value; sync(); };
  input.onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      composer.requestSubmit();
    }
  };
  composer.onsubmit = async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || input.disabled) return;
    const backend = agent.selected();
    const thread = active.id ? active : await createThread(question.slice(0, 60));
    if (!thread || thread.busy) return;
    thread.busy = true;
    thread.draft = "";
    thread.status = "Starting…";
    thread.messages.push({role: "user", text: question});
    paint(thread);
    try {
      const result = await streamChat({conversation_id: thread.id, question, backend}, step => {
        thread.status = step.step + (step.status === "done" ? " ✓" : "…");
        if (active === thread) sync();
      });
      thread.messages.push({role: "assistant", answer_id: result.answer_id, payload: result});
      thread.status = "";
    } catch (error) {
      thread.messages.pop();
      thread.status = error.message;
      thread.draft = question;
    } finally {
      thread.busy = false;
      paint(thread);
      if (host.isConnected && !host.closest("[hidden]")) agent.refresh();
    }
  };

  async function load() {
    sync();
    create.disabled = true;
    try {
      const rows = await json("conversations");
      for (const row of rows) add(row);
      if (rows.length) await choose(rows[0].id);
      else {
        select.add(new Option("New conversation", 0));
        active = {id: 0, draft: "", messages: []};
        paint(active);
      }
    } catch {
      failure(messages, "Cannot load conversations.", load);
    }
  }
  agent.refresh();
  load();
}
