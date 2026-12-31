"""Opt in with PAPERTRAIL_BROWSER=1. Uses an isolated local server and no model."""
import json
import os
import socket
import time
from pathlib import Path
from threading import Thread

import pytest
import yaml

from papertrail.config import load_settings
from papertrail.pipeline import index, sections

pytestmark = pytest.mark.skipif(os.getenv("PAPERTRAIL_BROWSER") != "1",
                                reason="set PAPERTRAIL_BROWSER=1 to run Chromium")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    import uvicorn

    from papertrail.web.app import create_app

    root = tmp_path_factory.mktemp("reader")
    marker = Path(__file__).parent.resolve() / "fixtures" / "marker"
    config = {"corpus": {"name": "browser"}, "ui": {"preset": "reader"},
              "source": {"marker_dir": str(marker), "documents_file": "docs.yaml"}}
    (root / "corpus.yaml").write_text(yaml.safe_dump(config))
    docs = [{"doc_id": doc, "title": doc, "has_fulltext": True}
            for doc in ("simple", "listgroup_br")]
    docs.append({"doc_id": "stub", "title": "Summary", "has_fulltext": False})
    (root / "docs.yaml").write_text(yaml.safe_dump(docs))
    settings = load_settings(root, create_dirs=True)
    assert settings.sqlite_path.is_relative_to(root)
    sections.main(["--corpus", str(root)])
    index.run(settings)
    app = create_app(settings, root_path="/kb")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "server failed to start"
                time.sleep(0.05)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}/kb/"
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN"))
        yield b
        b.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort())
    page.set_default_timeout(5000)
    yield page
    page.close()
    assert not errors


@pytest.mark.parametrize("width", [390, 1366])
def test_result_local_citations_and_back(page, app_url, width):
    from playwright.sync_api import expect
    page.set_viewport_size({"width": width, "height": 800})
    results = [
        {"answer": "First [1] and literal `[1]`.",
         "citations": [{"id": 1, "doc_id": "simple", "node_id": "0002"}]},
        {"answer": "Second [1].",
         "citations": [{"id": 1, "doc_id": "listgroup_br", "node_id": "0003"}]},
    ]
    response = page.request.post(app_url + "api/answers?strict=true", data={"results": results})
    assert response.ok
    path = response.json()["url"]
    assert path.startswith("/kb/#answer=")
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    page.goto(app_url + path.split("/")[-1])
    expect(page.locator(".chip")).to_have_count(2)
    for control, source in [(".chip", "0002"), (".ref-nav", "0003")]:
        item = page.locator(control).nth(0 if source == "0002" else 1)
        item.click()
        expect(page.locator(".selected")).to_have_attribute("data-node-id", source)
        page.locator(".doc-header .back").click()
        expect(item).to_be_focused()
    assert not any("/api/conversations" in req or "/api/health" in req for req in requests)
    assert page.evaluate("document.body.scrollWidth <= innerWidth")


def test_reader_navigation_and_retry(page, app_url):
    from playwright.sync_api import expect
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    page.goto(app_url)
    expect(page.locator("#workspaces [aria-pressed=true]")).to_have_text("Reader")
    page.get_by_role("button", name="Observations", exact=True).click()
    expect(page.locator(".selected")).to_have_text("Observations")
    page.route("**/api/documents/simple", lambda r: r.fulfill(status=404, json={}), times=1)
    page.locator("#searchBox").fill("bold")
    page.locator(".search-hit").first.click()
    page.get_by_role("button", name="Retry").click()
    expect(page.locator(".selected")).to_contain_text("bold")
    assert "node=0002" in page.url
    page.reload()
    expect(page.locator(".selected")).to_contain_text("bold")
    expect(page.locator(".doc img")).to_have_attribute("src", "/kb/assets/simple/page_0_figure_0.jpeg")
    page.get_by_role("button", name="Library").click()
    page.locator(".group-header").last.click()
    page.locator(".leaf[data-doc-id=stub]").click()
    expect(page.locator(".doc")).to_contain_text("Metadata only")
    assert not any("/api/conversations" in req or "/api/health" in req for req in requests)


def test_reply_and_drafts_follow_their_thread(page, app_url):
    from playwright.sync_api import expect
    conversations = [{"id": 1, "name": "First"}, {"id": 2, "name": "Second"}]
    page.route("**/api/conversations", lambda r: r.fulfill(json=conversations))
    page.route("**/messages", lambda r: r.fulfill(json=[]))
    pending = []
    page.route("**/api/chat", lambda route: pending.append(route))
    page.goto(app_url + "#mode=research")
    page.fill("#chatInput", "Question in first")
    page.click("#sendBtn")
    page.select_option("#convoSelect", "2")
    page.fill("#chatInput", "Draft in second")
    done = {"event": "done", "answer_id": "a", "results": [{"answer": "Reply in first"}]}
    pending[0].fulfill(content_type="text/event-stream", body="data: " + json.dumps(done) + "\n\n")
    page.select_option("#convoSelect", "1")
    expect(page.locator(".answer")).to_have_text("Reply in first")
    page.select_option("#convoSelect", "2")
    expect(page.locator("#messages")).not_to_contain_text("Reply in first")
    expect(page.locator("#chatInput")).to_have_value("Draft in second")
    page.get_by_role("button", name="Reader", exact=True).click()
    page.get_by_role("button", name="Research", exact=True).click()
    expect(page.locator("#chatInput")).to_have_value("Draft in second")


def test_latest_source_wins_while_loading_and_across_layouts(page, app_url):
    from playwright.sync_api import expect
    pending = []
    page.route("**/api/documents/simple", lambda r: pending.append(r))
    page.goto(app_url + "#mode=research")
    page.locator(".leaf[data-doc-id=simple]").click()
    page.fill("#searchBox", "bold")
    page.locator(".search-hit").first.click()
    assert len(pending) == 1
    pending[0].continue_()
    expect(page.locator(".selected")).to_contain_text("bold")
    page.get_by_role("button", name="Reader", exact=True).click()
    page.get_by_role("button", name="Hide sidebar").click()
    expect(page.locator("#start")).to_be_hidden()
    page.set_viewport_size({"width": 360, "height": 740})
    expect(page.locator(".selected")).to_contain_text("bold")
    page.get_by_role("button", name="Library", exact=True).click()
    expect(page.locator("#searchBox")).to_have_value("bold")
    assert page.evaluate("document.body.scrollWidth <= innerWidth")


def test_first_send_and_recoverable_failure(page, app_url):
    from playwright.sync_api import expect
    page.route("**/api/conversations", lambda r: r.fulfill(
        json=[] if r.request.method == "GET" else {"id": 7, "name": "First question"}))
    requests = []

    def fail(route):
        requests.append(route.request.post_data_json)
        route.fulfill(content_type="text/event-stream",
                      body='data: {"event":"error","message":"Agent offline"}\n\n')

    page.route("**/api/chat", fail)
    page.goto(app_url + "#mode=research")
    page.fill("#chatInput", "First question")
    page.click("#sendBtn")
    expect(page.locator(".step")).to_have_text("Agent offline")
    expect(page.locator("#chatInput")).to_have_value("First question")
    assert len(requests) == 1 and requests[0]["conversation_id"] == 7

def test_compact_panel_switch_preserves_reading_position(page, app_url):
    from playwright.sync_api import expect
    page.set_viewport_size({"width": 390, "height": 740})
    page.goto(app_url + "#mode=reader&doc=listgroup_br")
    expect(page.locator(".prose")).to_be_visible()
    position = page.locator("#docView").evaluate("view => { view.scrollTop = 180; return view.scrollTop; }")
    assert position > 0
    page.get_by_role("button", name="Contents", exact=True).click()
    page.get_by_role("button", name="Document", exact=True).click()
    expect(page.locator(".prose")).to_be_visible()
    assert page.locator("#docView").evaluate("view => view.scrollTop") == position


@pytest.mark.parametrize("width", [390, 1366])
def test_manuscript_review(page, app_url, width):
    from playwright.sync_api import expect
    page.set_viewport_size({"width": width, "height": 800})
    requests = []
    page.on("request", lambda req: requests.append((req.method, req.url)))
    page.goto(app_url + "#mode=verify")
    page.get_by_role("button", name="Manuscript", exact=True).click()
    file = page.locator("#manuscript input[type=file]")
    data = {
        "format": "papertrail.manuscript.v1", "title": "Spectra",
        "blocks": [[r"\section{Methods} The first claim ", {"claim_id": "one"},
                    ". Another claim ", {"claim_id": "two"}, {"claim_id": "three"}, "."]],
        "citations": [
            {"claim_id": "two", "key": "A", "doc_id": "simple", "verdict": "not_supported",
             "explanation": "Different claim.", "evidence": [
                 {"node_id": "0002", "quote": "This wording changed."},
                 {"node_id": "missing", "quote": "Missing node."}]},
            {"claim_id": "one", "key": "A", "doc_id": "simple", "verdict": "supported",
             "explanation": "See both measurements.", "evidence": [
                 {"node_id": "0002", "quote": "This is bold and italic text", "page": 1},
                 {"node_id": "0006", "quote": "This is a footnote."}]},
            {"claim_id": "three", "key": "B", "doc_id": None, "verdict": "unchecked",
             "explanation": "", "evidence": []},
        ],
    }

    def upload(payload):
        file.set_input_files({"name": "draft.json", "mimeType": "application/json",
                              "buffer": json.dumps(payload).encode()})

    upload(data)
    detail = page.locator(".assessment")
    expect(detail).to_contain_text("See both measurements.")
    expect(detail.locator(".passage").first).to_contain_text("Open matching passage")
    page.get_by_role("button", name="Read draft").click()
    expect(detail).to_be_hidden()
    page.get_by_role("button", name="Show review").click()
    expect(detail).to_be_visible()
    if width > 740:
        expect(page.locator(".selected")).to_have_attribute("data-node-id", "0002")
    second = detail.locator(".passage").last
    second.click()
    expect(page.locator(".selected")).to_have_attribute("data-node-id", "0006")
    page.get_by_role("button", name="Back to Manuscript").click()
    expect(second).to_be_focused()
    detail.locator("select").select_option("partial")
    detail.locator("textarea").fill("Check wavelength limits")
    page.locator(".inline-cite").nth(1).click()
    expect(detail).to_contain_text("Different claim.")
    expect(detail).to_contain_text("Quote differs")
    expect(detail).to_contain_text("Passage unavailable")
    expect(detail.locator("select")).to_have_value("")
    detail.get_by_role("button", name="Next").click()
    expect(detail).to_contain_text("No verified passages")
    expect(page.locator(".selected")).not_to_be_visible()
    expect(page.locator("#manuscript")).to_contain_text("1/3 reviewed")
    with page.expect_download() as download:
        page.get_by_role("button", name="Save review").click()
    saved = json.loads(download.value.path().read_text())
    assert saved["citations"][1]["decision"] == "partial"
    assert saved["citations"][1]["verdict"] == "supported"
    upload(saved)
    expect(detail.locator("textarea")).to_have_value("Check wavelength limits")
    upload({**data, "blocks": [[{"claim_id": "one"}, {"claim_id": "one"}]]})
    expect(page.locator("#manuscript [role=alert]")).to_contain_text("Cannot open")
    expect(detail.locator("textarea")).to_have_value("Check wavelength limits")
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert all(method == "GET" and "/api/chat" not in url for method, url in requests)
