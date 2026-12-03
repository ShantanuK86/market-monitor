"""Read-only, local dashboard for observed market-monitor evidence."""

import argparse
from contextlib import closing
import html
import json
import sqlite3
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE = Path(__file__).resolve().parent


def open_db(path):
    if Path(path).exists():
        connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    else:
        connection = sqlite3.connect(':memory:')
        connection.executescript('CREATE TABLE evidence(candidate INTEGER, first_seen REAL, published REAL, url TEXT, '
                                 'title TEXT, body TEXT, market TEXT, publisher TEXT, origin TEXT); '
                                 'CREATE TABLE health(id TEXT, status TEXT, checked REAL, detail TEXT);')
    connection.row_factory = sqlite3.Row
    return connection


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%d %b %Y %H:%M UTC") if value is not None else "Unknown"


def link(url, label):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return esc(label)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>'


CSS = """
:root{color-scheme:dark;--bg:#0b111c;--card:#151f2f;--line:#304057;--text:#eaf2fa;--muted:#a7b7c9;--accent:#8bd3ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:36px 20px 70px}h1{font-size:clamp(26px,4vw,38px);margin:5px 0}h2{font-size:20px;margin:0 0 12px}h3{font-size:16px;margin:0 0 7px}
a{color:var(--accent)}.muted{color:var(--muted)}.eyebrow{color:var(--accent);text-transform:uppercase;letter-spacing:.14em;font-size:12px;font-weight:700}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:27px 0}nav a{border:1px solid var(--line);border-radius:9px;padding:9px 15px;text-decoration:none;color:var(--text)}nav a[aria-current=page]{background:#21435f}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:28px}.stat,.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px}.stat span,.meta{color:var(--muted);font-size:13px}.stat strong{display:block;font-size:30px}
.list{display:grid;gap:12px}.card{overflow-wrap:anywhere}.empty{padding:26px;border:1px dashed var(--line);border-radius:10px;color:var(--muted)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{padding:10px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;overflow-wrap:anywhere}th{color:var(--muted)}
.badge{background:#254b63;color:#ceefff;border-radius:5px;padding:3px 8px;font-size:12px}.warn{background:#56402c;color:#ffdbac}.off{background:#354052;color:#d1dbe6}footer{color:var(--muted);margin-top:30px;font-size:12px}
"""


def render_reports(c):
    cutoff = time.time() - 86400
    rows = c.execute("SELECT * FROM evidence WHERE candidate=1 AND first_seen>? AND (published IS NULL OR published>?) ORDER BY first_seen DESC LIMIT 200", (cutoff, cutoff)).fetchall()
    cards = []
    for row in rows:
        body = f'<p>{esc(row["body"][:500])}</p>' if row["body"] else ""
        cards.append(f'<article class="card"><h3>{link(row["url"], row["title"])}</h3>{body}<div class="meta">'
                     f'{esc(row["market"])} · {esc(row["publisher"])} · Published: {timestamp(row["published"])} · '
                     f'First seen: {timestamp(row["first_seen"])} · {esc(row["origin"])}</div></article>')
    return '<h2>Issue candidates in the last 24 hours</h2><p class="muted">Latest 200 observations; review each original report.</p>' + (
        '<div class="list">' + ''.join(cards) + '</div>' if cards else '<div class="empty">No observed candidates. This does not confirm service health.</div>')


def render_sources(c, sources):
    health = {row["id"]: row for row in c.execute("SELECT * FROM health")}
    rows = []
    for source in sources:
        state = health.get(source["id"])
        active = bool(source.get("enabled") and source.get("approved"))
        status = state["status"] if state else ("Awaiting first check" if active else "Disabled")
        css = "" if status == "ok" else (" warn" if active else " off")
        checked = timestamp(state["checked"] if state else None)
        detail = state["detail"] if state else "Not checked"
        rows.append(f'<tr><td>{link(source["url"], source["id"])}</td><td>{esc(source.get("market", "Unknown"))}</td>'
                    f'<td><span class="badge{css}">{esc(status)}</span></td><td>{checked}</td><td>{esc(detail)}</td></tr>')
    return '<h2>Source status</h2><p class="muted">Disabled sources are not monitored. OK means only that the last fetch succeeded.</p>' \
           '<div class="scroll"><table><thead><tr><th>Source</th><th>Market</th><th>Status</th><th>Last checked</th><th>Detail</th></tr></thead><tbody>' \
           + ''.join(rows) + '</tbody></table></div>'


def render_clusters(c, model_path):
    try:
        if not c.execute('SELECT 1 FROM evidence WHERE candidate=1 LIMIT 1').fetchone():
            return '<h2>Multilingual semantic clusters</h2><div class="empty">No observed candidates to cluster.</div>'
        from monitor import report
        result = report(c, model_path)
    except (RuntimeError, ImportError, OSError, ValueError) as exc:
        return f'<h2>Semantic clusters</h2><div class="empty">Unavailable: {esc(exc)}. Install the local model described in README.md.</div>'
    cards = []
    for group in result["clusters"]:
        refs = ''.join('<li>' + link(item["url"], item["title"]) + '</li>' for item in group["evidence"])
        status = group["status"].replace("_", " ")
        css = ' warn' if group["status"] == 'watch' else ''
        markets = esc(', '.join(group["source_markets"]))
        cards.append(f'<article class="card"><h3>{esc(group["label"])}</h3><span class="badge{css}">{esc(status)}</span>'
                     f'<p class="meta">{group["unique_texts"]} unique texts · Markets: {markets}</p><ul>{refs}</ul></article>')
    return '<h2>Multilingual semantic clusters</h2><p class="muted">Computed on request from the local model; labels and links come from actual evidence.</p>' + (
        '<div class="list">' + ''.join(cards) + '</div>' if cards else '<div class="empty">No observed candidates to cluster.</div>')


def render(view, stats, content):
    nav = ''.join(f'<a href="/?view={name}" {"aria-current=page" if view == name else ""}>{label}</a>'
                  for name, label in [('reports', 'Reports'), ('sources', 'Sources'), ('clusters', 'Clusters')])
    tiles = ''.join(f'<div class="stat"><span>{label}</span><strong>{number}</strong></div>' for label, number in stats)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><title>Market Monitor</title><style>{CSS}</style></head><body><main>
<div class="eyebrow">Local monitoring dashboard</div><h1>Samsung TV service signals</h1>
<p class="muted">Public source observations · timestamps in UTC · refreshes every 60 seconds</p>
<nav aria-label="Views">{nav}</nav><section class="stats" aria-label="Counts">{tiles}</section><section>{content}</section>
<footer>Reports are unconfirmed signals. A source market does not establish a user's location. No data is generated by this dashboard.</footer>
</main></body></html>'''


def make_handler(db_path, config_path, model_path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            view = parse_qs(parts.query).get('view', ['reports'])[0]
            if parts.path != '/' or view not in {'reports', 'sources', 'clusters'}:
                self.send_error(404)
                return
            try:
                sources = json.loads(Path(config_path).read_text(encoding='utf-8'))
                with closing(open_db(db_path)) as c:
                    cutoff = time.time() - 86400
                    candidates = c.execute('SELECT count(*) FROM evidence WHERE candidate=1 AND first_seen>? AND (published IS NULL OR published>?)', (cutoff, cutoff)).fetchone()[0]
                    observed = c.execute('SELECT count(*) FROM evidence WHERE first_seen>?', (cutoff,)).fetchone()[0]
                    errors = c.execute("SELECT count(*) FROM health WHERE status IN ('error','blocked','rate_limited','empty')").fetchone()[0]
                    stats = [('Issue candidates / 24h', candidates), ('New records / 24h', observed),
                             ('Enabled sources', sum(bool(s.get('enabled') and s.get('approved')) for s in sources)), ('Sources needing review', errors)]
                    content = {'reports': lambda: render_reports(c), 'sources': lambda: render_sources(c, sources),
                               'clusters': lambda: render_clusters(c, model_path)}[view]()
                body = render(view, stats, content).encode('utf-8')
            except (OSError, sqlite3.Error, json.JSONDecodeError) as exc:
                self.send_error(500, 'Unable to read monitor data: ' + str(exc)[:120])
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler


def main():
    parser = argparse.ArgumentParser(description='Run the read-only local market monitor UI')
    parser.add_argument('--db', default=str(BASE / 'monitor.db'))
    parser.add_argument('--config', default=str(BASE / 'sources.json'))
    parser.add_argument('--model', default=str(BASE / 'models/multilingual'))
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(args.db, args.config, args.model))
    print(f'Dashboard: http://127.0.0.1:{server.server_port}/')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
