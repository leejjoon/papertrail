// Resolve relative to the installed application, including a proxy mount prefix.
async function request(path, data, signal) {
  const response = await fetch(`api/${path}`, {
    signal, cache: "no-store",
    ...(data === undefined ? {} : {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
    }),
  });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response;
}

export async function json(path, data, signal) {
  return (await request(path, data, signal)).json();
}

const cache = new Map();
const pending = new Map();
export async function loadDocument(id) {
  if (cache.has(id)) return cache.get(id);
  if (!pending.has(id)) {
    const task = json(`documents/${encodeURIComponent(id)}`).then(doc => {
      if (doc.doc_id !== id || typeof doc.has_fulltext !== "boolean" ||
          typeof doc.html !== "string" || !Array.isArray(doc.tree)) {
        throw new Error("Invalid document response");
      }
      if (cache.size >= 12) cache.delete(cache.keys().next().value);
      cache.set(id, doc);
      return doc;
    }).finally(() => pending.delete(id));
    pending.set(id, task);
  }
  return pending.get(id);
}

// The chat endpoint sends one JSON object per SSE data frame.
export async function streamChat(data, progress) {
  const response = await request("chat", data);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) throw new Error("The reply ended early. Try again.");
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop();
      for (const frame of frames) {
        if (!frame.startsWith("data:")) continue;
        const event = JSON.parse(frame.slice(5));
        if (event.event === "step") progress(event);
        if (event.event === "done") return event;
        if (event.event === "error") throw new Error(event.message);
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
