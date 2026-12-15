# Azure + AI tools directory

**Live:** https://daverendon.github.io/octen/

This is a searchable directory of 20 Azure and AI developer tools: Microsoft Foundry, MCP servers, agent frameworks, search and RAG, IDE tools, and evaluation and observability. Every entry links to its sources. All the research was done with [Octen](https://octen.ai) Web Search and Image Search, and every entry was reviewed by hand.

Built by Dave Rendon, https://blog.azinsider.net

> Disclosure: I got early access to Octen as part of their champions program. These are my own views.

## Why it needs search

Azure AI tooling changes every week, and no single list stays current. Building 20 entries with docs, repo, pricing, website, last update and an image takes a lot of lookups, plus follow-up searches to fill the gaps.

## How it was built

1. **Discovery.** Six queries (`seeds.txt`) returned 60 candidate pages (`candidates.csv`). From those, 20 tools were chosen.
2. **Follow-up.** One combined web search per tool filled in docs, repo, pricing, website and last update. That's 20 searches instead of 80.
3. **Images.** One Image Search call per tool provided each card's image, linked to its source page.
4. **Review.** Descriptions were written by hand, and wrong picks were fixed by hand (see the `notes` column in `entries.csv`).

| | Calls | Median latency |
|---|---|---|
| Web Search | 26 | 420 ms |
| Image Search | 20 | 620 ms |

Total cost was about $0.07 on pay as you go.

### One real query and the card it produced

```
POST https://api.octen.ai/search
{"query": "Azure MCP Server official docs GitHub pricing latest release", "count": 10}
```

```json
{
  "title": "MCP Registry | Azure MCP Server",
  "url": "https://github.com/mcp/com.microsoft/azure",
  "time_published": "2026-10-21T23:24:18Z",
  "highlight": "... **Azure MCP Server** - Available via npm: `@azure/mcp` ... Check out the [documentation](https://learn.microsoft.com/azure/developer/azure-mcp-server/) ..."
}
```

That result became the Azure MCP Server card: the repo link, the docs link from the same search, and the last update date. The card's image came from one Image Search call, `{"inputs":[{"type":"text","data":"Azure MCP Server logo"}]}`, whose top result was the GitHub social card for Azure/azure-mcp.

Every call is logged in `runs/queries.jsonl`, and the raw responses are in `runs/raw/`.

## What worked

- Fast: about 0.4 s per web search.
- Fresh: most entries show updates from the same week I ran it.
- Structured: each result includes the published date, a highlight and a favicon, which made the follow-up step simple.

## What I'd improve

- Some results came back as localized Microsoft Learn pages or Google Translate wrappers, so I added a filter.
- A few picks were wrong: a GitHub Enterprise pricing page on two tools, a samples repo instead of the main repo, and a CLI repo for LangSmith. I fixed these by hand.
- Queries like "logo" returned cover and hero images more often than logos. One was a mismatch (an Elastic image for the Microsoft MCP catalog), so I swapped in the second result.
- Highlights were often install steps rather than descriptions, so I wrote the descriptions myself.
- Image Search needed a payment method or promo code on file, even with a starting balance.

## Build your own directory

Fork the repo, rewrite `seeds.txt` for your niche, and run:

```bash
export OCTEN_API_KEY=your_key
python octen_dir.py discover            # seed queries -> candidates.csv
# add the tools you want to entries.csv (name, category, website)
python octen_dir.py run                 # follow-up search + images + build + stats
python octen_dir.py run --no-images     # skip Image Search
```

The script uses the Python 3.9+ standard library only. Results are cached in `runs/cache/`, so re-runs don't repeat API calls. The page is written to `index.html` at the repo root, which GitHub Pages serves.

The [Octen Search Plan](https://octen.ai/pricing#search-plans) includes unlimited Web Search. Image Search has its own monthly allowance.
