# Samsung Market Monitor v2

**Live demo:** https://shantanuk86.github.io/market-monitor/ (static GitHub Pages showcase)

API-free, local proof of concept. No sample complaints, generated incident data, credentials, TV testing, external LLM or proxy bypass. Python, SQLite, requests, BeautifulSoup, local Sentence Transformers. This is generated implementation code, not a claim of human authorship. Evidence is extracted from source responses or explicitly marked imported/unverified.

## Live UI showcase

[Open the GitHub Pages demo](https://shantanuk86.github.io/market-monitor/) · [Browse the source registry](https://shantanuk86.github.io/market-monitor/#sources)

![Overview of the deployed market monitor UI](docs/dashboard.png)

The hosted page is a static, navigable showcase of the actual 62-entry source registry across 30 market labels. Filter sources by region or type and inspect the Reports and Clusters views. It does not collect live reports or claim confirmed incidents. Run the Python monitor and local dashboard below for actual collection and evidence review.

## Setup
Python 3.10+; install dependencies from an approved internal mirror or offline wheels (`pip install -r requirements.txt`). Obtain the complete `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` model from an approved artifact repository and copy it into `models/multilingual`. The model is not bundled. The monitor does not download it. Model reference: https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2

Review site terms and company policy; set `enabled` and `approved` true only for sources with appropriate authorization. All sources ship disabled. Existing Google RSS feeds can replace the constructed queries, or import evidence from your existing pipelines. The built-in HTTP client uses existing environment proxy and TLS configuration; use REQUESTS_CA_BUNDLE for approved corporate CA if required. Never disable TLS verification.

```
python monitor.py once
python monitor.py health
python monitor.py run
# In another terminal:
python monitor.py report --model models/multilingual
python monitor.py import --file /path/to/your/real-export.json
```

## Local dashboard

In another terminal, run `python dashboard.py` and open `http://127.0.0.1:8765/`.
The read-only UI shows source status, observed issue candidates with original links, and multilingual semantic clusters. The Clusters page computes on request only when the local model is installed. Empty views do not establish service health. Pages refresh every 60 seconds; the server binds to loopback and adds no dependencies. Use `--db`, `--config`, `--model`, or `--port` for custom paths or port.

Import schema: array of objects with `source`, `market`, `url`, `title`, optional `body`, `publisher`, `published` (ISO 8601 with timezone or RFC 2822). No example evidence is included. Imported evidence is explicitly unverified and does not independently trigger alerts. Existing status crawlers can export this schema. Use a distinct new database from v1.

## Source policy and actual limits
33 public community/forum listings located via web search, 29 proposed Google News RSS locale queries spanning 30 market labels. See [COVERAGE.md](COVERAGE.md) for each source and region. Each listing has a verification note; new entries include their exact public reference URL. Public search visibility is not a direct HTTP test or permission to crawl. RSS query URLs are constructed and untested. Reddit omitted from automated scraping: https://redditinc.com/policies/user-agreement . No undisclosed API, scraping proxy, CAPTCHA circumvention or credential trick. The site-specific published maximum rates are not established; 900 seconds is a conservative design floor, not a guarantee. A single scheduler process should run per shared corporate egress budget. The Samsung pages share one budget; Google feeds share another; with 24 pages a full Samsung cycle takes at least 360 minutes, not 15 minutes per page. The 29 Google News locale feeds similarly require at least 435 minutes per full shared-host cycle. Robots refresh costs an additional slot per origin every day. To achieve 15-minute per-region coverage with one shared host, use approved aggregate feeds or negotiate access. No automatic redirects; registry must be reviewed if URL changes. HTTP 403/407/challenge suspends group; HTTP 429 pauses entire group for at least one hour. To reset a block after authorization, stop process and review health; remove corresponding host row and affected health rows from SQLite. Robots checked from persisted cache every 24h; cached policy is applied before each content request. No retries outside budget. 304 uses previously validated content. Parser flags empty extraction rather than inventing content. Forum parsing is title/link only; no detail pages or comment scraping. For forum records, published date is unknown, not guessed. A source market is not user location.

## Clustering
Multilingual embeddings computed locally from original titles and snippets. Keyword-based issue prefilter (English, Korean, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Turkish, Indonesian, Vietnamese, Japanese, Arabic, Thai, Swedish) limits scope; may miss paraphrases. Complete-link cosine threshold 0.76 is a tunable uncalibrated starting point. Identical text deduplicated within clusters, URL deduplicated in database. Review candidates require three distinct dated crawled reports and at least two publisher labels; labels are not proof of independent reporters. Forum-only clusters without publication timestamps appear as watch signals. Report is limited to 2,000 newest candidates first observed in the last day. No claim of confirmed outage. No LLM-generated summary. Cluster label is actual evidence title. No automatic regional tests. Reports are on-demand, scheduler collects continuously. The local dashboard requests a report when its Clusters view is opened.

## Verification boundaries
Public listings were found via web search on 2026-12-04; new regional selectors and locale queries have not been validated against live site responses. Direct container DNS resolution failed; actual raw markup, RSS, robots, terms and corporate proxy accessibility have not been validated. No live data is bundled. The local embedding dependency/model was unavailable in the execution environment, so semantic inference has not been executed here. Local checks cover syntax, registry consistency, and dashboard rendering with an empty database and a temporary test record. Crawling and semantic inference remain untested here. See verification.txt. Do not present this as production-ready or 100% verified.
