#!/usr/bin/env python3
"""Technical SEO Audit Tool - crawl a website and export on-page issues to CSV.

Designed by Asad Sharif
"""
import argparse
import csv
import sys
import time
from collections import defaultdict, deque
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

USER_AGENT = "TechnicalSEOAuditTool/1.0"
TITLE_RANGE = (30, 60)
DESCRIPTION_RANGE = (70, 160)
FIELDS = [
    "url", "status", "final_url", "response_ms", "title", "title_length",
    "meta_description", "description_length", "h1_count", "h1", "canonical",
    "noindex", "word_count", "images_missing_alt", "internal_links",
    "has_json_ld", "issues",
]


def normalize(url):
    """Drop the fragment and give a bare domain a trailing slash."""
    url = urldefrag(url.strip())[0]
    parts = urlparse(url)
    return parts._replace(
        scheme=parts.scheme.lower(), netloc=parts.netloc.lower(), path=parts.path or "/"
    ).geturl()


def analyze_html(html, url, x_robots_tag=""):
    """Return (on-page data, list of issues, set of link URLs) for one page."""
    soup = BeautifulSoup(html, "html.parser")
    issues = []

    title_tag = soup.find("title")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    if not title:
        issues.append("Missing title")
    elif len(title) < TITLE_RANGE[0]:
        issues.append("Title too short")
    elif len(title) > TITLE_RANGE[1]:
        issues.append("Title too long")

    metas = defaultdict(list)
    for tag in soup.find_all("meta"):
        metas[(tag.get("name") or "").lower()].append((tag.get("content") or "").strip())
    description = metas["description"][0] if metas["description"] else ""
    if not description:
        issues.append("Missing meta description")
    elif len(description) < DESCRIPTION_RANGE[0]:
        issues.append("Meta description too short")
    elif len(description) > DESCRIPTION_RANGE[1]:
        issues.append("Meta description too long")

    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    if not h1s:
        issues.append("Missing H1")
    elif len(h1s) > 1:
        issues.append("Multiple H1s")

    base_tag = soup.find("base", href=True)
    base = urljoin(url, base_tag["href"]) if base_tag else url

    canonical_tag = soup.find("link", rel="canonical", href=True)
    canonical = normalize(urljoin(base, canonical_tag["href"])) if canonical_tag else ""
    if not canonical:
        issues.append("Missing canonical")
    elif canonical != normalize(url):
        issues.append("Canonical points to another URL")

    directives = ",".join(metas["robots"] + metas["googlebot"] + [x_robots_tag]).lower()
    noindex = "noindex" in directives or "none" in [d.strip() for d in directives.split(",")]
    if noindex:
        issues.append("Noindex")

    # alt="" is valid for decorative images, so only a missing attribute counts.
    missing_alt = sum(1 for img in soup.find_all("img") if not img.has_attr("alt"))
    if missing_alt:
        issues.append("Images missing alt")

    has_json_ld = bool(soup.find("script", type="application/ld+json"))
    if not soup.find("meta", attrs={"name": "viewport"}):
        issues.append("Missing viewport")

    links = set()
    for a in soup.find_all("a", href=True):
        try:
            link = normalize(urljoin(base, a["href"]))
        except ValueError:
            continue
        if link.startswith(("http://", "https://")):
            links.add(link)

    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    body = soup.body or soup

    data = {
        "title": title, "title_length": len(title),
        "meta_description": description, "description_length": len(description),
        "h1_count": len(h1s), "h1": " | ".join(h1s), "canonical": canonical,
        "noindex": noindex, "word_count": len(body.get_text(" ").split()),
        "images_missing_alt": missing_alt, "has_json_ld": has_json_ld,
    }
    return data, issues, links


def flag_duplicates(rows):
    """Add an issue to indexable pages that share a title or meta description."""
    for field, label in (("title", "Duplicate title"),
                         ("meta_description", "Duplicate meta description")):
        groups = defaultdict(list)
        for row in rows:
            if row.get(field) and not row.get("noindex"):
                groups[row[field].lower()].append(row)
        for group in groups.values():
            if len(group) > 1:
                for row in group:
                    row["issues"].append(label)


class Auditor:
    def __init__(self, start_url, max_pages=100, delay=0.5, timeout=15):
        self.start = normalize(start_url)
        self.host = urlparse(self.start).netloc
        self.max_pages, self.delay, self.timeout = max_pages, delay, timeout
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.robots = RobotFileParser()
        self.robots.parse([])
        self.site_notes = []
        self.linked_from = defaultdict(set)
        self.blocked = set()

    def check_site_files(self):
        root = "{0.scheme}://{0.netloc}".format(urlparse(self.start))
        sitemaps = []
        try:
            r = self.session.get(root + "/robots.txt", timeout=self.timeout)
            if r.status_code == 200:
                self.robots.parse(r.text.splitlines())
                sitemaps = self.robots.site_maps() or []
                self.site_notes.append("robots.txt: found")
            else:
                self.site_notes.append(f"robots.txt: not found (HTTP {r.status_code})")
        except requests.RequestException as exc:
            self.site_notes.append(f"robots.txt: error ({type(exc).__name__})")
        for sitemap in sitemaps or [root + "/sitemap.xml"]:
            try:
                code = self.session.get(sitemap, timeout=self.timeout).status_code
                state = "found" if code == 200 else f"not found (HTTP {code})"
            except requests.RequestException as exc:
                state = f"error ({type(exc).__name__})"
            self.site_notes.append(f"Sitemap {sitemap}: {state}")

    def fetch(self, url):
        row = dict.fromkeys(FIELDS, "")
        row.update(url=url, issues=[])
        try:
            r = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            row["status"] = "ERROR"
            row["issues"].append(f"Request failed: {type(exc).__name__}")
            return row, set()
        final = normalize(r.url)
        row.update(status=r.history[0].status_code if r.history else r.status_code,
                   final_url=final, response_ms=round(r.elapsed.total_seconds() * 1000))
        if r.status_code >= 400:
            row["issues"].append(f"Broken page (HTTP {r.status_code})")
            return row, set()
        if r.history:
            row["issues"].append("Redirect")
            if len(r.history) > 1:
                row["issues"].append("Redirect chain")
            # The destination is audited as its own row.
            return row, {final}
        if "html" not in r.headers.get("Content-Type", "").lower():
            return row, set()
        data, issues, links = analyze_html(r.content, url, r.headers.get("X-Robots-Tag", ""))
        row.update(data)
        row["issues"].extend(issues)
        internal = {link for link in links if urlparse(link).netloc == self.host}
        row["internal_links"] = len(internal)
        return row, internal

    def run(self):
        self.check_site_files()
        queue, seen, rows = deque([self.start]), {self.start}, []
        while queue and len(rows) < self.max_pages:
            url = queue.popleft()
            if not self.robots.can_fetch(USER_AGENT, url):
                self.blocked.add(url)
                continue
            if rows:
                time.sleep(self.delay)
            row, links = self.fetch(url)
            rows.append(row)
            print(f"[{len(rows)}] {row['status']} {url}", file=sys.stderr)
            if len(rows) == 1 and row["final_url"]:
                # Follow a start redirect such as example.com -> www.example.com.
                self.host = urlparse(row["final_url"]).netloc
            for link in sorted(links):
                if urlparse(link).netloc != self.host:
                    continue
                self.linked_from[link].add(url)
                if link not in seen:
                    seen.add(link)
                    queue.append(link)
        flag_duplicates(rows)
        return rows


def write_csv(rows, path):
    def safe(value):
        # Stop spreadsheet apps from running crawled text as a formula.
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            out = {**row, "issues": "; ".join(row["issues"])}
            writer.writerow({k: safe(v) for k, v in out.items()})


def print_summary(auditor, rows):
    counts = defaultdict(int)
    for row in rows:
        for issue in row["issues"]:
            counts[issue] += 1
    print(f"\nPages checked: {len(rows)}")
    for note in auditor.site_notes:
        print(note)
    if auditor.blocked:
        print(f"Skipped (blocked by robots.txt): {len(auditor.blocked)}")
    print("\nIssues:" if counts else "\nNo issues found.")
    for issue, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        print(f"  {n:>4}  {issue}")
    for row in rows:
        if row["status"] == "ERROR" or any(i.startswith("Broken") for i in row["issues"]):
            sources = sorted(auditor.linked_from[row["url"]])[:3]
            print(f"  Broken: {row['url']}  linked from: {', '.join(sources) or 'start URL'}")


def main():
    p = argparse.ArgumentParser(description="Crawl a website and export technical SEO issues to CSV.")
    p.add_argument("url", help="Start URL, e.g. https://example.com")
    p.add_argument("-m", "--max-pages", type=int, default=100)
    p.add_argument("-d", "--delay", type=float, default=0.5, help="seconds between requests")
    p.add_argument("-o", "--output", default="seo_report.csv")
    args = p.parse_args()
    if args.max_pages < 1 or args.delay < 0:
        p.error("--max-pages must be at least 1 and --delay cannot be negative")
    url = args.url if "://" in args.url else "https://" + args.url
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc:
        p.error("enter a valid http(s) URL")
    auditor = Auditor(url, args.max_pages, args.delay)
    rows = auditor.run()
    write_csv(rows, args.output)
    print_summary(auditor, rows)
    print(f"\nReport saved to {args.output}")


if __name__ == "__main__":
    main()
