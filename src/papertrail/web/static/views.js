export function el(tag, style, text) {
  const item = document.createElement(tag);
  if (style) item.className = style;
  if (text != null) item.textContent = text;
  return item;
}

export function button(text, click, style = "action") {
  const item = el("button", style, text);
  item.type = "button";
  item.onclick = click;
  return item;
}

export function failure(host, message, retry) {
  const note = el("div", "empty", message);
  note.setAttribute("role", "alert");
  note.append(el("br"), button("Retry", retry));
  host.replaceChildren(note);
}

export function links(item) {
  const nodes = document.createDocumentFragment();
  const list = item.external_links || (item.ads_url ? [{label: "ADS", url: item.ads_url}] : []);
  for (const link of list) {
    if (!/^https?:\/\//i.test(link.url)) continue;
    const a = el("a", "external", link.label + " ↗");
    a.href = link.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    nodes.append(a);
  }
  return nodes;
}

let mathReady;
function loadMath() {
  const base = "https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/";
  const style = el("link");
  style.rel = "stylesheet";
  style.href = base + "katex.min.css";
  document.head.append(style);
  function script(file) {
    return new Promise((resolve, reject) => {
      const tag = el("script");
      tag.src = base + file;
      tag.onload = resolve;
      tag.onerror = reject;
      document.head.append(tag);
    });
  }
  return script("katex.min.js").then(() => script("contrib/auto-render.min.js"));
}

export async function typeset(host) {
  if (!host.textContent.includes("$")) return;
  // Keep raw TeX readable when offline. Never block the first paint on the CDN.
  mathReady ??= loadMath();
  try { await mathReady; } catch { return; }
  if (!host.isConnected) return;
  window.renderMathInElement?.(host, {
    delimiters: [{left: "$$", right: "$$", display: true}, {left: "$", right: "$", display: false}],
    throwOnError: false,
  });
}

export function preference(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch { /* Private browsing may disallow storage. */ }
}
