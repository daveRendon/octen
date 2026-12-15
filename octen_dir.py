#!/usr/bin/env python3
"""Azure + AI tools directory, researched with Octen Web Search and Image Search.

Standard library only. Set OCTEN_API_KEY first.

  python octen_dir.py discover            # run seed queries, collect candidates
  python octen_dir.py enrich              # follow-up searches + images for entries.csv
  python octen_dir.py enrich --no-images  # skip Image Search
  python octen_dir.py run                 # enrich + build + stats
  python octen_dir.py build               # write docs/index.html

Every API call is logged to runs/queries.jsonl (query, count, latency, request_id)
and the raw JSON is saved under runs/raw/ so you can screenshot real results.
"""
import argparse, csv, html, json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

BASE = os.environ.get("OCTEN_API_URL", "https://api.octen.ai")
HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
RAW = RUNS / "raw"
SEEDS = HERE / "seeds.txt"
CANDIDATES = HERE / "candidates.csv"
ENTRIES = HERE / "entries.csv"
SITE = HERE / "docs"

FIELDS = ["name", "category", "description", "website", "docs", "repo",
          "pricing", "last_update", "image", "image_source", "sources", "notes"]

# One combined follow-up search per entry fills docs, repo, pricing, website,
# description and last update. Results are cached, so re-runs cost nothing.
FOLLOWUP_SUFFIX = "official docs GitHub pricing latest release"


_last_call = [0.0]
MIN_INTERVAL = 0.2  # seconds between calls: stays well under the 10 QPS limit


CACHE = RUNS / "cache"


def call(path, body):
    import hashlib
    ck = hashlib.sha1((path + json.dumps(body, sort_keys=True)).encode()).hexdigest()[:16]
    cf = CACHE / f"{ck}.json"
    if cf.exists():
        print(f"[cache] {path} {body.get('query') or body['inputs'][0].get('data')!r}")
        return json.loads(cf.read_text())
    wait = MIN_INTERVAL - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.time()
    key = os.environ.get("OCTEN_API_KEY")
    if not key:
        sys.exit("Set OCTEN_API_KEY first.")
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(),
        headers={"x-api-key": key, "Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        data = {"code": e.code, "msg": e.read().decode(errors="replace")}
    except urllib.error.URLError as e:
        data = {"code": -1, "msg": str(e.reason)}
    ms = round((time.time() - t0) * 1000)
    RAW.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    (RAW / f"{stamp}{path.replace('/', '_')}.json").write_text(json.dumps(
        {"request": {"path": path, **body}, "response": data}, indent=2))
    query = body.get("query") or body.get("inputs", [{}])[0].get("data")
    results = (data.get("data") or {}).get("results") or []
    with open(RUNS / "queries.jsonl", "a") as f:
        f.write(json.dumps({"at": stamp, "endpoint": path, "query": query,
                            "results": len(results), "client_ms": ms,
                            "api_latency": (data.get("meta") or {}).get("latency"),
                            "request_id": data.get("request_id"),
                            "code": data.get("code")}) + "\n")
    print(f"[{path}] {query!r} -> {len(results)} results in {ms} ms")
    if data.get("code") not in (0, None):
        print("  error:", data.get("msg"))
    else:
        CACHE.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(results))
    return results


def web(query, count=10, **extra):
    return call("/search", {"query": query, "count": count,
                            "highlight": {"enable": True, "max_tokens": 200}, **extra})


def images(query, count=5):
    return call("/image-search", {"inputs": [{"type": "text", "data": query}],
                                  "count": count})


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def discover(args):
    seeds = [l.strip() for l in SEEDS.read_text().splitlines()
             if l.strip() and not l.startswith("#")]
    seen = {r["url"]: r for r in read_csv(CANDIDATES)}
    for q in seeds:
        for r in web(q, count=args.count):
            url = r.get("url")
            if url and url not in seen:
                seen[url] = {"title": r.get("title", ""), "url": url,
                             "domain": urlparse(url).netloc,
                             "highlight": (r.get("highlight") or "")[:300].replace("\n", " "),
                             "found_by": q}
    write_csv(CANDIDATES, list(seen.values()),
              ["title", "url", "domain", "highlight", "found_by"])
    print(f"\n{len(seen)} candidate pages in {CANDIDATES.name}. "
          f"Pick your entries and add them to {ENTRIES.name} (name, category, website).")


def classify(name, results, row):
    """Fill fields from ONE combined search instead of one search per field."""
    used = set()
    bad = ("translate.google.", "/commit/", "/ja-jp/", "/ko-kr/", "/fr-ca/", "/lb-lu/", "/et-ee/")
    results = [r for r in results if not any(b in r.get("url", "").lower() for b in bad)]
    def first(pred):
        for r in results:
            u = r.get("url", "")
            if u and pred(u.lower()):
                return r
    picks = {
        "repo": first(lambda u: "github.com/" in u and u.count("/") >= 4),
        "docs": first(lambda u: "learn.microsoft.com" in u or "/docs" in u or "docs." in u),
        "pricing": first(lambda u: "pricing" in u),
    }
    for field, r in picks.items():
        if r and not row.get(field):
            row[field] = r["url"]; used.add(r["url"])
    if not row.get("website"):
        r = first(lambda u: "github.com" not in u and "reddit.com" not in u
                  and "youtube.com" not in u)
        if r:
            row["website"] = r["url"]; used.add(r["url"])
    if not row.get("description"):
        r = next((r for r in results if r.get("highlight")), None)
        if r:
            row["description"] = " ".join(r["highlight"].split())[:240]
            row["notes"] = (row.get("notes", "") + " | description from search snippet: rewrite").strip(" |")
            used.add(r["url"])
    if not row.get("image"):
        # Fallback with zero extra calls: favicon returned by Web Search.
        host = urlparse(row.get("website", "")).netloc
        r = next((r for r in results if r.get("favicon") and urlparse(r.get("url", "")).netloc == host),
                 next((r for r in results if r.get("favicon")), None))
        if r:
            row["image"] = r["favicon"]; row["image_source"] = "favicon from Octen Web Search"
    dates = sorted(r.get("time_published") or "" for r in results if r.get("time_published"))
    if dates and not row.get("last_update"):
        row["last_update"] = dates[-1]
    return used


def enrich(args):
    rows = read_csv(ENTRIES)
    for row in rows:
        for k in FIELDS:
            row[k] = row.get(k) or ""
        if args.only and row["name"] != args.only:
            continue
        sources = set(filter(None, row["sources"].split(" ")))
        res = web(f"{row['name']} {FOLLOWUP_SUFFIX}", count=10)
        sources |= classify(row["name"], res, row)
        if args.images and (not row["image"] or row["image_source"].startswith("favicon")):
            imgs = images(f"{row['name']} logo", count=3)
            if imgs:
                row["image"] = imgs[0].get("thumbnail") or imgs[0].get("url", "")
                row["image_source"] = imgs[0].get("source_page", "")
        row["sources"] = " ".join(sorted(s for s in sources if s))
    write_csv(ENTRIES, rows, FIELDS)
    print(f"\nUpdated {ENTRIES.name}. Review every filled field by hand before publishing.")


def build(args):
    rows = read_csv(ENTRIES)
    cats = sorted({r["category"] for r in rows if r.get("category")})
    esc = lambda s: html.escape(s or "", quote=True)

    def link(label, url):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener">{label}</a>' if url else ""

    cards = []
    for r in rows:
        src = " ".join(link(f"[{i+1}]", u) for i, u in enumerate(r.get("sources", "").split()))
        img = (f'<img src="{esc(r["image"])}" alt="" loading="lazy" onerror="this.remove()">' if r.get("image") else "")
        cards.append(f"""<article data-cat="{esc(r.get('category'))}"
 data-text="{esc((r.get('name','') + ' ' + r.get('description','') + ' ' + r.get('category','')).lower())}">
 {img}<h2>{esc(r.get('name'))}</h2><span class="cat">{esc(r.get('category'))}</span>
 <p>{esc(r.get('description'))}</p>
 <p class="links">{link('Website', r.get('website'))} {link('Docs', r.get('docs'))}
 {link('Repo', r.get('repo'))} {link('Pricing', r.get('pricing'))}</p>
 <p class="meta">{('Last update: ' + esc(r['last_update'][:10])) if r.get('last_update') else ''}
 <span class="src">Sources: {src}</span>
 {(' &middot; ' + link('Image source', r.get('image_source'))) if r.get('image_source','').startswith('http') else ''}</p></article>""")
    opts = "".join(f'<option>{esc(c)}</option>' for c in cats)
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Azure + AI tools directory</title><style>
body{{font-family:system-ui,sans-serif;margin:0;background:#0b0f17;color:#e6e9ef}}
header{{padding:24px;max-width:1100px;margin:auto}} h1{{margin:0 0 8px}}
.bar{{display:flex;gap:8px;margin-top:12px}} input,select{{padding:10px;border-radius:8px;border:1px solid #334;background:#121826;color:inherit;font-size:15px}}
input{{flex:1}} main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px;padding:0 24px 40px;max-width:1100px;margin:auto}}
article{{background:#121826;border:1px solid #223;border-radius:12px;padding:16px}}
article img{{width:100%;aspect-ratio:16/9;object-fit:cover;background:#fff;border-radius:8px;margin-bottom:10px;display:block}}
h2{{font-size:18px;margin:0 0 4px}} .cat{{font-size:12px;color:#8ab4ff}} a{{color:#8ab4ff}}
.meta{{font-size:12px;color:#99a}} footer{{text-align:center;font-size:13px;color:#99a;padding:20px}}
</style></head><body><header><h1>Azure + AI tools directory</h1>
<p>{len(rows)} tools, researched with Octen Web Search and Image Search. Every entry links its sources.
Updated {datetime.now(timezone.utc):%Y-%m-%d}.</p>
<div class="bar"><input id="q" placeholder="Search tools..."><select id="c"><option value="">All categories</option>{opts}</select></div>
<p id="n"></p></header><main>{''.join(cards)}</main>
<footer>Built with Octen. Entries reviewed by hand.</footer>
<script>
const q=document.getElementById('q'),c=document.getElementById('c'),n=document.getElementById('n');
function f(){{let k=0;document.querySelectorAll('article').forEach(a=>{{
const ok=a.dataset.text.includes(q.value.toLowerCase())&&(!c.value||a.dataset.cat===c.value);
a.style.display=ok?'':'none';k+=ok}});n.textContent=k+' shown';}}
q.oninput=f;c.onchange=f;f();
</script></body></html>"""
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(page, encoding="utf-8")
    print(f"Wrote {SITE / 'index.html'} with {len(rows)} entries.")


def stats(args):
    log = RUNS / "queries.jsonl"
    if not log.exists():
        sys.exit("No queries logged yet.")
    rows = [json.loads(l) for l in log.read_text().splitlines() if l.strip()]
    by = {}
    for r in rows:
        by.setdefault(r["endpoint"], []).append(r)
    for ep, rs in by.items():
        ms = sorted(r["client_ms"] for r in rs)
        print(f"{ep}: {len(rs)} calls, median {ms[len(ms)//2]} ms, "
              f"errors {sum(1 for r in rs if r.get('code') not in (0, None))}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    d = s.add_parser("discover"); d.add_argument("--count", type=int, default=10); d.set_defaults(fn=discover)
    e = s.add_parser("enrich"); e.add_argument("--only")
    e.add_argument("--no-images", dest="images", action="store_false"); e.set_defaults(fn=enrich)
    s.add_parser("build").set_defaults(fn=build)
    s.add_parser("stats").set_defaults(fn=stats)
    r = s.add_parser("run", help="enrich + build + stats in one go")
    r.add_argument("--only"); r.add_argument("--no-images", dest="images", action="store_false")
    r.set_defaults(fn=lambda a: (enrich(a), build(a), stats(a)))
    a = p.parse_args()
    a.fn(a)
