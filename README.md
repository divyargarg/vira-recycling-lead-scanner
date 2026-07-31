# VIRA Recycling — SEC EDGAR Lead Scanner

An AI-agent-style B2B lead generation pipeline that mines public SEC filings
to find companies discussing plastic waste, recycled material content, and
circular-economy initiatives — surfacing potential trading partners
(both waste **generators** and raw-material **buyers**) for a plastics
recycling and trading business.

Built as part of the [VIRA Holdings Co. LLC](https://vira-holdings.com)
project family, for **VIRA Recycling** — the division that buys industrial
plastic scrap from manufacturers and supplies processed raw material back
to companies that need it.

---

## The idea

Public companies are legally required to disclose material business
information in SEC filings (10-Ks, 10-Qs). A growing number voluntarily
discuss plastic waste generation, recycled content usage, and
sustainability initiatives in their **Risk Factors** and **Business**
sections — often years before that information shows up anywhere else
searchable.

Most small businesses in materials trading rely entirely on inbound
inquiries, trade shows, and word of mouth. This tool instead turns a
**free, public, government data source** into an active, continuously
refreshable prospecting list — the same category of "read a passive data
source, surface an active signal" pattern used elsewhere in this project
(e.g. the High Point Market exhibitor scrape used to map competitive/trade
landscape for VIRA Home and VIRA Supply).

This is a **discovery tool, not a demand guarantee** — exactly like the
HPMKT data before it. A company mentioning "recycled PET" in a filing is
worth researching and reaching out to; it is not a confirmed buyer or
seller. Always verify the actual filing context before outreach.

---

## Why this data source (and not something scraped)

| | This tool (SEC EDGAR) | Scraping review sites |
|---|---|---|
| Legal basis | Free, public, official U.S. government API | Often explicitly prohibited by Terms of Service |
| Auth required | None | Often requires bypassing bot protection |
| Data quality | Companies' own legally-filed disclosures | Unverified user-generated content |
| Rate limits | Documented, generous (10 req/s) | Aggressive anti-scraping measures |

SEC EDGAR's Full-Text Search API (`efts.sec.gov`) is the same public data
source used by financial analysts, journalists, and researchers — not a
gray-area scraping target.

---

## How it works

```
┌─────────────────┐     ┌──────────────────┐     ┌───────────────────┐
│  Keyword list     │ ──▶ │  SEC EDGAR Full-  │ ──▶ │  De-duplicate &    │
│  (plastic terms)  │     │  Text Search API  │     │  score by company  │
└─────────────────┘     └──────────────────┘     └───────────────────┘
                                                              │
                                                              ▼
                                            ┌──────────────────────────────┐
                                            │  CSV + JSON output, ranked    │
                                            │  by number of keyword matches │
                                            └──────────────────────────────┘
                                                              │
                                                    (optional, --summarize)
                                                              ▼
                                            ┌──────────────────────────────┐
                                            │  Claude drafts a one-line      │
                                            │  outreach angle per lead       │
                                            └──────────────────────────────┘
```

1. **Search** — queries EDGAR for each configured keyword phrase (e.g.
   `"recycled HDPE"`, `"post-consumer resin"`) across recent 10-K and 10-Q
   filings.
2. **Aggregate** — merges results by company, so a company matching
   multiple plastic-material terms scores higher (stronger signal than a
   single passing mention).
3. **Enrich** — maps SIC industry codes to readable industry names and
   pulls company location, so you can immediately see *what kind* of
   company it is (bottler, plastics manufacturer, medical device maker,
   etc.) without opening every filing.
4. **Export** — writes a ranked CSV (for spreadsheet review) and JSON
   (for programmatic use) to `output/`.
5. **Optionally summarize** — if you provide an Anthropic API key, Claude
   drafts a one-line, human-readable "why this might be a lead" note per
   company, using the matched keywords and industry context as source
   material for a plausible outreach angle. **Always verify against the
   real filing before using this in actual outreach** — this step
   generates useful starting drafts, not confirmed facts.

---

## Quickstart

```bash
git clone <this-repo-url>
cd vira-recycling-lead-scanner
pip install -r requirements.txt

python edgar_scanner.py
```

That's it — no API key, no signup, no config required for the basic scan.
Results land in `output/leads_<timestamp>.csv` and `.json`.

### With AI-generated lead notes

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python edgar_scanner.py --summarize
```

### Custom lookback window

```bash
python edgar_scanner.py --days 180   # search filings from the last 180 days
```

---

## Sample output format

See [`sample_output/EXAMPLE_leads_format.csv`](sample_output/EXAMPLE_leads_format.csv)
for the exact column structure a real scan produces. **That file contains
illustrative placeholder rows only** — it demonstrates the output format,
not real scan results (this repo intentionally does not ship real scan
data, since results should be refreshed against current filings, not
committed as a stale snapshot).

Columns:

| Column | Description |
|---|---|
| Company Name | Entity name as registered with the SEC |
| CIK | SEC's unique Central Index Key for the company |
| Industry | Human-readable industry, mapped from SIC code |
| SIC Code | Raw Standard Industrial Classification code |
| Location | Company's registered business location |
| Lead Score | Number of distinct keywords matched (higher = stronger signal) |
| Matched Keywords | Which specific phrases triggered the match |
| Most Recent Filing Date | Date of the most recent matching filing |
| Most Recent Filing URL | Direct link to read the actual filing |

---

## Extending this

- **Tune the keyword list** in `edgar_scanner.py` (`KEYWORDS`) — the
  current list targets plastics/recycling for VIRA Recycling. The exact
  same pattern works for VIRA Home (e.g. `"organic cotton"`,
  `"recycled polyester fiber"`) or VIRA Supply (hospitality procurement,
  commercial textile disclosures) by swapping the keyword list.
- **Add form types** — `FORM_TYPES` currently covers `10-K` and `10-Q`.
  Adding `8-K` catches real-time events like new plant announcements;
  `DEF 14A` (proxy statements) often contains additional ESG detail.
- **Schedule it** — this script has no state beyond its output files, so
  it's trivial to run on a cadence:
  - **GitHub Actions** (free for public/small private repos): a scheduled
    workflow that runs weekly and commits new results, or emails them.
  - **Windows Task Scheduler**: run `python edgar_scanner.py` on a
    weekly recurring trigger.
- **Feed results into a CRM** — the JSON output is structured for easy
  import into HubSpot, a spreadsheet-based pipeline, or any lead-tracking
  system.

---

## Rate limiting & good citizenship

This script respects SEC's fair-access guidance:
- Identifies itself with a descriptive `User-Agent` (update the contact
  email in `USER_AGENT` before running in production).
- Adds a `0.5` second delay between requests, keeping well under SEC's
  documented `10 requests/second` aggregate limit.
- Makes a small, fixed number of requests per run (one per keyword), not
  an unbounded crawl.

---

## Project structure

```
vira-recycling-lead-scanner/
├── edgar_scanner.py          # Main script — all logic lives here
├── requirements.txt          # Python dependencies
├── sample_output/
│   └── EXAMPLE_leads_format.csv   # Illustrative output format example
├── output/                   # Real scan results land here (gitignored)
├── .gitignore
├── LICENSE
└── README.md                 # This file
```

---

## Limitations & honest caveats

- **Keyword matching, not semantic understanding** — this finds filings
  containing specific phrases. A company might discuss "recycled content"
  using entirely different wording and be missed; conversely, a match
  doesn't guarantee the company is a genuine near-term prospect. Treat
  every result as a lead to research, not a confirmed opportunity.
- **EDGAR only covers U.S. public companies** — private companies and
  companies outside U.S. securities filing requirements won't appear
  here at all. This is one prospecting channel among several, not a
  complete market map.
- **The `--summarize` AI notes are drafts, not facts** — Claude generates
  these from the matched keywords and industry metadata alone (not the
  full filing text, to keep the tool fast and dependency-light). Always
  read the actual filing (linked in the output) before using an AI note
  in real outreach.

---

## License

MIT — see [LICENSE](LICENSE).

## About

Built for [VIRA Holdings Co. LLC](https://vira-holdings.com), a group of
companies operating across home textiles (VIRA Home), hospitality supply
(VIRA Supply), and industrial recycling (VIRA Recycling).
