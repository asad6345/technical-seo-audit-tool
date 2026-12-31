# Technical SEO Audit Tool

A small Python command-line tool that crawls a website, checks each page for common technical and on-page SEO issues, and saves the results to a CSV file.

## What it checks

| Area | Checks |
|---|---|
| Titles | Missing, too short, too long, duplicate |
| Meta descriptions | Missing, too short, too long, duplicate |
| Headings | Missing or multiple H1s |
| Indexing | Noindex (meta robots and X-Robots-Tag), canonical missing or pointing elsewhere |
| Links | Broken internal pages and where they are linked from, redirects, redirect chains |
| Images | Missing `alt` attributes |
| Mobile | Missing viewport tag |
| Site files | `robots.txt` and XML sitemap availability |

The report also lists response time, word count, internal link count and whether JSON-LD is present.

## Install

Requires Python 3.8 or later.

```bash
git clone https://github.com/asad6345/technical-seo-audit-tool.git
cd technical-seo-audit-tool
pip install -r requirements.txt
```

## Usage

```bash
python seo_audit.py https://example.com
python seo_audit.py https://example.com --max-pages 300 --delay 1 --output report.csv
```

| Option | Default | Meaning |
|---|---|---|
| `-m`, `--max-pages` | 100 | Maximum URLs to check |
| `-d`, `--delay` | 0.5 | Seconds between requests |
| `-o`, `--output` | seo_report.csv | Report file |

The crawler follows `robots.txt` rules and stays on the starting host. Please audit only sites you own or have permission to crawl.

## Good to know

- Pages are read as raw HTML. Content added by JavaScript is not seen.
- Title (30-60) and description (70-160) lengths are rules of thumb based on typical search result display, not Google ranking rules. Multiple H1s are likewise a prompt to review, not an error.
- External links are not checked.

## Tests

```bash
pip install pytest
pytest
```

## Author

Designed by **Asad Sharif**, technical SEO specialist.
