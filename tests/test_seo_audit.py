import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seo_audit import Auditor, analyze_html, normalize, write_csv

GOOD = """<html><head><title>A perfectly sized page title for testing</title>
<meta name="viewport" content="width=device-width">
<meta name="description" content="%s"><link rel="canonical" href="/">
</head><body><h1>Hello</h1><img src="a.png" alt="">
<a href="/bad#x">1</a><a href="/missing">2</a><a href="/old">3</a>
<a href="/private/a">4</a><a href="https://external.test/">5</a><a href="mailto:a@b.c">6</a>
</body></html>""" % ("d" * 100)
BAD = '<html><head><meta name="robots" content="noindex"></head><body><h1>a</h1><h1>b</h1><img src="x"></body></html>'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        pages = {"/": GOOD, "/bad": BAD, "/new": BAD,
                 "/robots.txt": "User-agent: *\nDisallow: /private/"}
        if self.path == "/old":
            self.send_response(301)
            self.send_header("Location", "/new")
            self.end_headers()
            return
        self.send_response(200 if self.path in pages else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(pages.get(self.path, "nope").encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_normalize():
    assert normalize("HTTPS://Example.com#top") == "https://example.com/"


def test_good_page_has_no_issues():
    assert analyze_html(GOOD, "https://example.com/")[1] == []


def test_bad_page_issues():
    issues = analyze_html(BAD, "https://example.com/bad")[1]
    for expected in ("Missing title", "Missing meta description", "Multiple H1s",
                     "Missing canonical", "Noindex", "Images missing alt", "Missing viewport"):
        assert expected in issues


def test_x_robots_tag_noindex():
    assert "Noindex" in analyze_html(GOOD, "https://example.com/", "noindex")[1]


def test_crawl(site):
    auditor = Auditor(site, delay=0)
    auditor.session.trust_env = False
    rows = {r["url"].replace(site, ""): r for r in auditor.run()}
    assert set(rows) == {"/", "/bad", "/missing", "/old", "/new"}
    assert rows["/missing"]["issues"] == ["Broken page (HTTP 404)"]
    assert rows["/old"]["status"] == 301
    assert auditor.blocked == {site + "/private/a"}


def test_csv_formula_is_escaped(tmp_path):
    out = tmp_path / "r.csv"
    write_csv([{"url": "u", "title": "=1+1", "issues": []}], out)
    assert "'=1+1" in out.read_text(encoding="utf-8-sig")
