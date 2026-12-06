"""`papertrail inbox`: a local page for handing hand-downloaded papers to a corpus.

A separate app and port from `serve`, so the reader and its sessions are never touched.
See `papertrail.inbox` for what each request does.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from ..inbox import Inbox, InboxError, NeedsConfirm


class ConvertRequest(BaseModel):
    keys: Optional[List[str]] = None
    confirm: bool = False


def create_app(inbox: Inbox) -> FastAPI:
    app = FastAPI(title="papertrail inbox")

    @app.get("/", response_class=HTMLResponse)
    def page():
        return PAGE

    @app.get("/api/papers")
    def papers():
        return {"ask_above": inbox.ask_above, "corpus": str(inbox.corpus), "papers": inbox.rows()}

    @app.post("/api/upload/{key}")
    async def upload(key: str, file: UploadFile = File(...), force: bool = Form(False),
                     replace: bool = Form(False)):
        data = await file.read()
        try:
            return inbox.receive(key, data, force=force, replace=replace)
        except InboxError as e:
            return JSONResponse({"error": str(e), "needs_force": e.needs_force}, status_code=e.status)

    @app.post("/api/convert")
    def convert(req: ConvertRequest):
        try:
            return {"queued": inbox.convert(req.keys, confirm=req.confirm)}
        except NeedsConfirm as e:
            return JSONResponse({"needs_confirm": e.count, "ask_above": e.ask_above}, status_code=409)
        except InboxError as e:
            raise HTTPException(e.status, str(e))

    return app


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>papertrail inbox</title>
<style>
 body{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#222}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#666;margin-bottom:16px}
 table{border-collapse:collapse;width:100%} td,th{padding:6px 8px;border-bottom:1px solid #e3e3e3;vertical-align:top;text-align:left}
 th{font-weight:600;color:#555;font-size:12px;text-transform:uppercase}
 .st{font-size:12px;padding:2px 8px;border-radius:10px;white-space:nowrap}
 .missing{background:#fde8e8;color:#9b1c1c}.received{background:#fef3c7;color:#92400e}
 .converted{background:#def7ec;color:#03543f}.needs{background:#eee;color:#555}
 .drop{border:2px dashed #bbb;border-radius:6px;padding:6px 10px;color:#666;cursor:pointer;min-width:150px;text-align:center}
 .drop.over{border-color:#2563eb;background:#eff6ff}
 .msg{font-size:12px;color:#555;margin-top:3px} .err{color:#b91c1c}
 .links a{margin-right:8px} .ax{font-size:11px;background:#e0e7ff;color:#3730a3;padding:1px 6px;border-radius:8px}
 button{font:inherit;padding:6px 14px} .bar{display:flex;gap:16px;align-items:center;margin:12px 0}
</style></head><body>
<h1>papertrail inbox</h1>
<div class="sub">Download each paper in your browser (the publisher's version; arXiv only where marked),
then drop the file on its row. Corpus: <span id="corpus"></span></div>
<div class="bar"><button id="conv">Convert received papers</button><span id="summary"></span></div>
<table><thead><tr><th>Paper</th><th>Get it from</th><th>Status</th><th>File</th></tr></thead>
<tbody id="rows"></tbody></table>
<input type="file" id="picker" accept=".pdf,.epub,application/pdf,application/epub+zip" hidden>
<script>
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let pickKey = null, notes = {};
async function load(){
  const d = await (await fetch("api/papers")).json();
  document.getElementById("corpus").textContent = d.corpus;
  const n = s => d.papers.filter(p => p.status === s).length;
  document.getElementById("summary").textContent =
    `${n("missing")} missing · ${n("received")} received · ${n("converted")} converted · ${n("needs an id")} need an id`
    + (n("received") > d.ask_above ? ` · more than ${d.ask_above} to convert: you will be asked to confirm` : "");
  document.getElementById("rows").innerHTML = d.papers.map(p => {
    const cls = {"missing":"missing","received":"received","converted":"converted"}[p.status] || "needs";
    const links = Object.entries(p.links || {}).map(([k,u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${k}</a>`).join("");
    const job = p.job ? `<div class="msg">conversion: ${esc(p.job.state)} ${esc(p.job.message)}</div>` : "";
    const note = notes[p.key] ? `<div class="msg ${notes[p.key].err ? "err" : ""}">${esc(notes[p.key].text)}</div>` : "";
    const canDrop = p.status === "missing" || p.status === "received";
    return `<tr><td><b>${esc(p.title) || esc(p.key)}</b><div class="msg">${esc(p.key)} · ${esc((p.authors||[]).join(", "))} ${esc(p.year)}
      ${p.arxiv_only ? '<span class="ax">arXiv only</span>' : ""}</div>${p.reason ? `<div class="msg">${esc(p.reason)}</div>` : ""}</td>
      <td class="links">${links}</td><td><span class="st ${cls}">${esc(p.status)}</span>${job}</td>
      <td>${canDrop ? `<div class="drop" data-key="${esc(p.key)}" data-has="${p.status === "received"}">${p.status === "received" ? "received · drop to replace" : "drop PDF/EPUB here or click"}</div>` : ""}${note}</td></tr>`;
  }).join("");
  document.querySelectorAll(".drop").forEach(el => {
    el.onclick = () => { pickKey = el.dataset.key; document.getElementById("picker").click(); };
    el.ondragover = e => { e.preventDefault(); el.classList.add("over"); };
    el.ondragleave = () => el.classList.remove("over");
    el.ondrop = e => { e.preventDefault(); el.classList.remove("over");
      if (e.dataTransfer.files[0]) send(el.dataset.key, e.dataTransfer.files[0], false, el.dataset.has === "true"); };
  });
  return d;
}
document.getElementById("picker").onchange = e => {
  const f = e.target.files[0]; e.target.value = "";
  const el = document.querySelector(`.drop[data-key="${pickKey}"]`);
  if (f) send(pickKey, f, false, el && el.dataset.has === "true");
};
async function send(key, file, force, replace){
  if (replace && !force && !confirm(`Replace the file already received for ${key}?`)) return;
  const fd = new FormData(); fd.append("file", file); fd.append("force", force); fd.append("replace", replace);
  const r = await fetch(`api/upload/${encodeURIComponent(key)}`, {method:"POST", body:fd});
  const d = await r.json();
  if (r.ok) notes[key] = {text: `saved as ${d.file} (${d.note})`};
  else if (d.needs_force && confirm(`${file.name}: ${d.error}\\n\\nKeep it anyway?`)) return send(key, file, true, replace);
  else notes[key] = {text: d.error, err: true};
  load();
}
document.getElementById("conv").onclick = async () => {
  let r = await fetch("api/convert", {method:"POST", headers:{"Content-Type":"application/json"}, body:"{}"});
  let d = await r.json();
  if (r.status === 409 && d.needs_confirm) {
    if (!confirm(`${d.needs_confirm} papers to convert (more than ${d.ask_above}). PDFs use Datalab credits. Go ahead?`)) return;
    r = await fetch("api/convert", {method:"POST", headers:{"Content-Type":"application/json"}, body:'{"confirm":true}'});
    d = await r.json();
  }
  if (!r.ok) { alert(d.detail || d.error || "conversion refused"); return; }
  poll();
};
async function poll(){ const d = await load(); if (d.papers.some(p => p.job && ["queued","running"].includes(p.job.state))) setTimeout(poll, 3000); }
load();
</script></body></html>
"""


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Serve the inbox page for papers a corpus still needs.")
    p.add_argument("--wanted", required=True, metavar="JSON", help="the wanted list")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8020)
    p.add_argument("--ask-above", type=int, default=None,
                   help="ask before converting more than this many papers (default: the wanted "
                        "list's convert_ask_above, else 30)")
    return p


def main(argv=None) -> None:
    import uvicorn

    args = build_arg_parser().parse_args(argv)
    inbox = Inbox(Path(args.wanted), ask_above=args.ask_above)
    print(f"papertrail inbox: {len(inbox.papers)} papers wanted; open http://{args.host}:{args.port}/")
    uvicorn.run(create_app(inbox), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
