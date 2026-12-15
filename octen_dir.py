#!/usr/bin/env python3
"""Azure + AI tools directory, researched with Octen Web Search and Image Search.

Standard library only. Set OCTEN_API_KEY first.

  python octen_dir.py discover            # run seed queries, collect candidates
  python octen_dir.py enrich              # follow-up searches + images for entries.csv
  python octen_dir.py enrich --no-images  # skip Image Search
  python octen_dir.py run                 # enrich + build + stats
  python octen_dir.py build               # write index.html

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
SITE = HERE  # index.html at the repo root, served by GitHub Pages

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


AUTHOR = "Dave Rendon"
BLOG = "https://blog.azinsider.net"
PLAN = "https://octen.ai/pricing#search-plans"


def run_numbers():
    log = RUNS / "queries.jsonl"
    rows = [json.loads(l) for l in log.read_text().splitlines() if l.strip()] if log.exists() else []
    out = {}
    for ep in ("/search", "/image-search"):
        ok = sorted(r["client_ms"] for r in rows if r["endpoint"] == ep and r.get("code") == 0)
        out[ep] = (len(ok), ok[len(ok) // 2] if ok else 0)
    return out


def example():
    """First real web search + image search for one entry, shown on the page."""
    for f in sorted(RAW.glob("*_search.json")):
        d = json.loads(f.read_text())
        if d["request"].get("query", "").startswith("Azure MCP Server"):
            r = d["response"]["data"]["results"][0]
            return {"query": d["request"]["query"],
                    "result": {k: r.get(k) for k in ("title", "url", "time_published")},
                    "highlight": (r.get("highlight") or "")[:160] + "..."}
    return None


def build(args):
    rows = read_csv(ENTRIES)
    cats = sorted({r["category"] for r in rows if r.get("category")})
    nums = run_numbers()
    ex = example()
    esc = lambda s: html.escape(s or "", quote=True)

    def link(label, url):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener">{label}</a>' if url else ""

    cards = []
    for r in rows:
        src = " ".join(link(f"[{i+1}]", u) for i, u in enumerate(r.get("sources", "").split()))
        img = (f'<img src="{esc(r["image"])}" alt="" loading="lazy" onerror="this.remove()">' if r.get("image") else "")
        isrc = link("image", r.get("image_source")) if r.get("image_source", "").startswith("http") else ""
        cards.append(f"""<article data-cat="{esc(r.get('category'))}"
 data-text="{esc((r.get('name','') + ' ' + r.get('description','') + ' ' + r.get('category','')).lower())}">
 {img}<span class="cat">{esc(r.get('category'))}</span><h3>{esc(r.get('name'))}</h3>
 <p>{esc(r.get('description'))}</p>
 <p class="links">{link('Website', r.get('website'))} {link('Docs', r.get('docs'))}
 {link('Repo', r.get('repo'))} {link('Pricing', r.get('pricing'))}</p>
 <p class="meta">{('Updated ' + esc(r['last_update'][:10]) + ' &middot; ') if r.get('last_update') else ''}sources {src}{(' &middot; ' + isrc) if isrc else ''}</p></article>""")
    chips = "".join(f'<button class="chip" data-c="{esc(c)}">{esc(c)}</button>' for c in cats)
    ws, wm = nums["/search"]; ims, imm = nums["/image-search"]
    ex_html = ""
    if ex:
        ex_html = f"""<section class="how"><div class="wrap"><h2>How it was built</h2>
<ol><li><b>Discovery.</b> Six Octen Web Search queries returned 60 candidate pages. I picked {len(rows)} tools.</li>
<li><b>Follow-up.</b> One combined search per tool filled docs, repo, pricing, website and last update.</li>
<li><b>Images.</b> One Octen Image Search call per tool for each card's image, linked to its source.</li>
<li><b>Review.</b> Descriptions written by hand; wrong picks fixed by hand. All results cached.</li></ol>
<p>A real follow-up query and the top result it returned:</p>
<pre>POST /search  {{"query": "{esc(ex['query'])}", "count": 10}}

{esc(json.dumps(ex['result'], indent=2))}</pre>
<p><a href="https://github.com/daveRendon/octen">Code, query log and raw responses on GitHub</a></p></div></section>"""
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Azure + AI tools directory</title>
<meta name="description" content="{len(rows)} Azure and AI developer tools, researched with Octen Web Search and Image Search, every entry linked to its sources.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{{--bg:#fff;--ink:#101418;--mute:#5a6472;--line:#e3e7ec;--acc:#0078d4;--hi:#ffd84a;--card:#fff}}
@media(prefers-color-scheme:dark){{:root{{--bg:#101418;--ink:#eef1f4;--mute:#9aa4b2;--line:#27303a;--acc:#4ea8ff;--card:#161c22}}}}
*{{box-sizing:border-box;min-width:0}} body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Manrope,system-ui,sans-serif}}
a{{color:var(--acc)}} .wrap{{max-width:1200px;margin:auto;padding:0 20px}}
.top{{display:flex;justify-content:space-between;align-items:center;padding:14px 20px;max-width:1200px;margin:auto;font-size:14px}}
.hero{{padding:36px 0 24px}} h1{{font-size:clamp(32px,5vw,52px);line-height:1.05;margin:0 0 12px;font-weight:800}}
.lede{{font-size:18px;color:var(--mute);max-width:70ch;margin:0 0 20px}}
.stats{{display:flex;flex-wrap:wrap;gap:12px;margin:0 0 24px}} .stat{{border:1px solid var(--line);border-radius:10px;padding:10px 16px}}
.stat b{{display:block;font-size:28px;font-weight:800}} .stat.k{{background:var(--hi);color:#101418;border-color:var(--hi)}}
.bar{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;position:sticky;top:0;background:var(--bg);padding:12px 0;z-index:2;border-bottom:1px solid var(--line)}}
input{{flex:1 1 260px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:inherit;font:inherit;font-size:16px}}
.chip{{border:1px solid var(--line);background:var(--card);color:inherit;border-radius:999px;padding:8px 14px;font:inherit;font-size:14px;cursor:pointer;min-height:40px}}
.chip.on{{background:var(--acc);color:#fff;border-color:var(--acc)}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:16px;padding:20px 0 40px}}
article{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;display:flex;flex-direction:column}}
article img{{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px;margin-bottom:12px;background:#f2f4f7}}
h3{{font-size:18px;margin:2px 0 6px}} .cat{{font-size:13px;color:var(--acc);font-weight:600}} article p{{margin:0 0 8px}}
.links a{{margin-right:10px;font-weight:600}} .meta{{font-size:13px;color:var(--mute);margin-top:auto}}
.how{{background:var(--ink);color:var(--bg);padding:40px 0}} .how a{{color:var(--hi)}} .how h2{{font-size:32px;margin:0 0 12px}}
pre{{background:rgba(127,127,127,.15);padding:14px;border-radius:10px;overflow-x:auto;font-size:13px}}
footer{{padding:28px 20px;text-align:center;font-size:14px;color:var(--mute)}}
</style></head><body>
<div class="top"><b>Azure + AI tools directory</b><span>Built by <a href="{BLOG}">{AUTHOR}</a></span></div>
<div class="wrap"><section class="hero">
<h1>{len(rows)} Azure and AI developer tools, every entry linked to its sources</h1>
<p class="lede">Foundry, MCP servers, agent frameworks, RAG and observability, researched with Octen Web Search and Image Search and reviewed by hand. Updated {datetime.now(timezone.utc):%B %d, %Y}.</p>
<div class="stats"><div class="stat k"><b>{len(rows)}</b>tools</div><div class="stat"><b>{ws}</b>web searches, median {wm} ms</div>
<div class="stat"><b>{ims}</b>image searches</div><div class="stat"><b>{len(cats)}</b>categories</div></div></section>
<div class="bar"><input id="q" type="search" placeholder="Search tools, for example MCP or agents" aria-label="Search tools">
<button class="chip on" data-c="">All</button>{chips}</div>
<p id="n" class="meta"></p><main>{''.join(cards)}</main></div>
{ex_html}
<footer>Built by <a href="{BLOG}">{AUTHOR}</a> &middot; Disclosure: I got early access to Octen as part of their champions program.
&middot; The <a href="{PLAN}">Octen Search Plan</a> includes unlimited Web Search.</footer>
<script>{{
const q=document.getElementById('q'),n=document.getElementById('n');let cat='';
function f(){{let k=0;document.querySelectorAll('article').forEach(a=>{{
const ok=a.dataset.text.includes(q.value.toLowerCase())&&(!cat||a.dataset.cat===cat);
a.style.display=ok?'':'none';k+=ok}});n.textContent=k+' shown';}}
document.querySelectorAll('.chip').forEach(b=>b.onclick=()=>{{cat=b.dataset.c;
document.querySelectorAll('.chip').forEach(x=>x.classList.toggle('on',x===b));f();}});
q.oninput=f;f();
}}</script></body></html>"""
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
        ok = sorted(r["client_ms"] for r in rs if r.get("code") == 0)
        med = ok[len(ok) // 2] if ok else 0
        print(f"{ep}: {len(ok)} successful calls, median {med} ms, "
              f"failed {len(rs) - len(ok)}")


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
