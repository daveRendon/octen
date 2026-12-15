# Azure + AI tools directory

A searchable directory of 20 Azure and AI developer tools, covering platform and SDKs, MCP, agent frameworks, search and RAG, IDE tools, and evaluation and observability. Each entry links to its sources.

Live site: https://daverendon.github.io/octen/

Disclosure: I'm part of Octen's champions program and got early access to their Web Search and Image Search APIs.

## How it was built

All research was done with [Octen](https://octen.ai) Web Search and Image Search:

1. **Discovery.** Six queries (see `seeds.txt`) returned 60 candidate pages (`candidates.csv`). From those, 20 tools were chosen.
2. **Follow-up.** One combined web search per tool filled in docs, repo, pricing, website and last update.
3. **Images.** One Image Search call per tool provided each card's image, with a link to the source page.
4. **Review.** Descriptions were written by hand, and wrong picks were fixed by hand (see the `notes` column in `entries.csv`).

Run totals: 26 web searches (median 420 ms, 0 errors) and 20 image searches (median 620 ms), about $0.07 on pay as you go.

Every API call is logged in `runs/queries.jsonl`, and the raw responses are in `runs/raw/`.

## Run it yourself

The script uses the Python 3.9+ standard library only.

```bash
export OCTEN_API_KEY=your_key
python octen_dir.py discover            # run seed queries, collect candidates
# add the tools you want to entries.csv (name, category, website)
python octen_dir.py run                 # follow-up search + images + build + stats
python octen_dir.py run --no-images     # skip Image Search
```

Results are cached in `runs/cache/`, so re-runs don't repeat API calls. The page is written to `docs/index.html` (served by GitHub Pages).

The Octen Search Plan includes unlimited Web Search: https://octen.ai/pricing#search-plans
