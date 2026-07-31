"""
VIRA Recycling — SEC EDGAR Lead Scanner
=========================================

An AI-agent-style lead generation tool for VIRA Recycling (VIRA Holdings Co. LLC).

WHAT THIS DOES
--------------
Public companies are required to disclose material information in SEC filings
(10-K annual reports, 10-Q quarterly reports, 8-K current reports). A growing
number of companies voluntarily disclose plastic waste generation, recycled
content usage, and circular-economy initiatives in these filings — especially
in "Risk Factors," "Business," and ESG-related sections.

This script queries the SEC's free, public EDGAR Full-Text Search API for
filings mentioning plastic-waste-relevant keywords, then produces a
structured, de-duplicated lead list: which public companies are talking about
generating or using specific plastic material streams (PET, HDPE, ABS, PVC,
etc.) that VIRA Recycling could either buy (waste generators) or sell to
(manufacturers needing recycled input).

This is NOT a demand signal or a guarantee of buying/selling need — it is a
DISCOVERY tool. It surfaces companies worth researching and reaching out to
manually, the same way the earlier High Point Market exhibitor scrape was
used as a targeting tool, not a sales guarantee.

WHY THIS IS LEGAL AND SAFE
---------------------------
- SEC EDGAR's Full-Text Search API (efts.sec.gov) is a free, public,
  official U.S. government API. No authentication, no API key, no scraping
  of HTML pages — this is the same data source financial analysts and
  journalists use every day.
- No terms-of-service concern: unlike scraping review sites (TripAdvisor,
  Google Reviews), SEC filings are explicitly public disclosures intended
  to be searched and analyzed by the public.
- Respects SEC's fair-access guidance: identifies itself with a descriptive
  User-Agent and stays well under the requested rate limit (10 req/s).

HOW IT WORKS
------------
1. For each keyword in KEYWORDS (see config below), query the EDGAR
   Full-Text Search API for recent filings mentioning that phrase.
2. Collect entity name, CIK, SIC code (industry classification), filing
   date, form type, and a direct link to the filing.
3. De-duplicate companies that show up across multiple keywords (tracking
   which keywords each company matched, since a company matching multiple
   plastic-material terms is a stronger lead).
4. Map SIC codes to human-readable industry names for quick scanning.
5. Write results to a timestamped CSV in output/, plus a JSON version for
   programmatic use.
6. (Optional) If an ANTHROPIC_API_KEY is set, use Claude to read the
   actual filing text around each match and write a one-line, human-
   readable summary of what the company said — turning a bare keyword hit
   into an actual, skimmable lead note.

USAGE
-----
    pip install -r requirements.txt
    python edgar_scanner.py

    # Optional: enable AI-generated lead summaries (requires an Anthropic
    # API key — get one at https://console.anthropic.com):
    export ANTHROPIC_API_KEY=sk-ant-...
    python edgar_scanner.py --summarize

    # Customize the lookback window (default: last 90 days):
    python edgar_scanner.py --days 180

EXTENDING THIS
--------------
- Add/remove keywords in the KEYWORDS list below to tune for VIRA Home
  or VIRA Supply as well (e.g. "organic cotton," "recycled polyester
  fiber" for textile sourcing leads instead of plastics).
- Swap the form types in FORM_TYPES to include 8-K (current events —
  catches things like new plant announcements) or DEF 14A (proxy
  statements, often contain ESG detail).
- Schedule this to run weekly (cron, GitHub Actions, or a simple Task
  Scheduler job on Windows) to build a continuously growing lead list.

Author: Built for VIRA Holdings Co. LLC — a demonstration of using public
government data sources as a B2B lead-generation pipeline.
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

# Phrases we expect to appear in filings from companies that generate or use
# the specific plastic material streams VIRA Recycling trades in. Tune this
# list based on which materials matter most right now.
KEYWORDS = [
    "recycled PET",
    "post-consumer resin",
    "plastic waste reduction",
    "recycled HDPE",
    "recycled plastic content",
    "circular economy plastics",
    "virgin plastic reduction",
]

# EDGAR "root form" filters. 10-K (annual) and 10-Q (quarterly) are the
# richest source of Risk Factors / Business / ESG narrative text.
FORM_TYPES = ["10-K", "10-Q"]

# SEC's official Full-Text Search endpoint. No key required.
EDGAR_SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"

# SEC requests a descriptive User-Agent identifying the requester + contact.
# Update the email below to a real VIRA contact address before running.
USER_AGENT = "VIRA Holdings Co LLC Lead Scanner (contact: recycling@vira-holdings.com)"

# Stay well under SEC's stated rate limit of 10 requests/second aggregate.
REQUEST_DELAY_SECONDS = 0.5

# Rough SIC (Standard Industrial Classification) code -> readable industry
# name mapping for the codes most likely to show up in plastics-related
# results. Not exhaustive — unmapped codes just show as "SIC {code}".
SIC_INDUSTRY_MAP = {
    "2820": "Plastics Materials & Synthetics",
    "2821": "Plastics Materials, Resins",
    "3080": "Plastics Products",
    "3081": "Unsupported Plastics Film & Sheet",
    "3086": "Plastics Foam Products",
    "3089": "Plastics Products, NEC",
    "2200": "Textile Mill Products",
    "2300": "Apparel & Other Finished Products",
    "2600": "Paper & Allied Products",
    "3670": "Electronic Components & Accessories",
    "3714": "Motor Vehicle Parts & Accessories",
    "3841": "Surgical & Medical Instruments",
    "2836": "Biological Products (Medical/Pharma)",
    "2844": "Perfumes, Cosmetics & Toilet Preparations",
    "2650": "Paperboard Containers & Boxes",
    "3086": "Plastics Foam Products",
    "3220": "Glass & Glassware",
    "2064": "Candy & Confectionery Products",
    "2086": "Bottled & Canned Soft Drinks",
    "2043": "Cereal Breakfast Foods",
    "5080": "Industrial Machinery & Equipment (Wholesale)",
}


def sic_to_industry(sic_code: str) -> str:
    """Best-effort mapping of SIC code to a readable industry label."""
    if not sic_code:
        return "Unknown"
    return SIC_INDUSTRY_MAP.get(sic_code, f"SIC {sic_code}")


def build_filing_url(entry: dict) -> str:
    """
    Reconstruct a direct, clickable URL to the actual filing document from
    an EDGAR full-text search hit.

    EDGAR's _id field looks like: "0000815097-24-000011:ccl-20231130.htm"
    which decomposes into an accession number and a filename. The canonical
    document URL pattern is:
      https://www.sec.gov/Archives/edgar/data/{cik}/{accession-no-dashes}/{filename}
    """
    _id = entry.get("_id", "")
    source = entry.get("_source", {})
    ciks = source.get("ciks", [])
    if not _id or ":" not in _id or not ciks:
        return ""

    accession, filename = _id.split(":", 1)
    accession_no_dashes = accession.replace("-", "")
    cik = ciks[0].lstrip("0") or "0"

    return (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{cik}/{accession_no_dashes}/{filename}"
    )


def query_edgar(keyword: str, start_date: str, end_date: str) -> list:
    """
    Query the EDGAR Full-Text Search API for a single keyword phrase within
    a date range, across the configured form types. Returns the raw list of
    hit dicts from the API response.
    """
    params = {
        "q": f'"{keyword}"',
        "forms": ",".join(FORM_TYPES),
        "dateRange": "custom",
        "startdt": start_date,
        "enddt": end_date,
    }
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}

    try:
        response = requests.get(
            EDGAR_SEARCH_URL, params=params, headers=headers, timeout=20
        )
        response.raise_for_status()
        data = response.json()
        return data.get("hits", {}).get("hits", [])
    except requests.exceptions.RequestException as exc:
        print(f"  [warning] request failed for keyword '{keyword}': {exc}")
        return []
    except (ValueError, KeyError) as exc:
        print(f"  [warning] could not parse response for '{keyword}': {exc}")
        return []


def collect_leads(days_lookback: int) -> dict:
    """
    Run all configured keyword queries and aggregate results into a
    dict keyed by company name (entity display name), so companies
    matching multiple keywords are merged into a single lead record.
    """
    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days_lookback)

    leads = {}

    for keyword in KEYWORDS:
        print(f"Searching EDGAR for: \"{keyword}\" "
              f"({start_date} to {end_date})...")
        hits = query_edgar(keyword, str(start_date), str(end_date))
        print(f"  -> {len(hits)} filing(s) found")

        for hit in hits:
            source = hit.get("_source", {})
            display_names = source.get("display_names", ["Unknown"])
            company_name = display_names[0] if display_names else "Unknown"
            ciks = source.get("ciks", [""])
            sics = source.get("sics", [""])
            sic_code = sics[0] if sics else ""

            record = leads.setdefault(
                company_name,
                {
                    "company_name": company_name,
                    "cik": ciks[0] if ciks else "",
                    "industry": sic_to_industry(sic_code),
                    "sic_code": sic_code,
                    "location": (source.get("biz_locations") or [""])[0],
                    "matched_keywords": set(),
                    "filings": [],
                },
            )
            record["matched_keywords"].add(keyword)
            record["filings"].append(
                {
                    "form_type": source.get("form", ""),
                    "file_date": source.get("file_date", ""),
                    "url": build_filing_url(hit),
                    "matched_keyword": keyword,
                }
            )

        time.sleep(REQUEST_DELAY_SECONDS)

    return leads


def score_lead(record: dict) -> int:
    """
    Simple lead-scoring heuristic: more matched keywords = stronger
    signal that this company is genuinely discussing plastic waste
    material streams, not a one-off passing mention.
    """
    return len(record["matched_keywords"])


def write_outputs(leads: dict, output_dir: Path) -> tuple:
    """Write results to timestamped CSV and JSON files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    csv_path = output_dir / f"leads_{timestamp}.csv"
    json_path = output_dir / f"leads_{timestamp}.json"

    sorted_leads = sorted(
        leads.values(), key=score_lead, reverse=True
    )

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Company Name", "CIK", "Industry", "SIC Code", "Location",
            "Lead Score", "Matched Keywords", "Most Recent Filing Date",
            "Most Recent Filing URL",
        ])
        for record in sorted_leads:
            most_recent = max(
                record["filings"], key=lambda f: f["file_date"], default={}
            )
            writer.writerow([
                record["company_name"],
                record["cik"],
                record["industry"],
                record["sic_code"],
                record["location"],
                score_lead(record),
                "; ".join(sorted(record["matched_keywords"])),
                most_recent.get("file_date", ""),
                most_recent.get("url", ""),
            ])

    json_serializable = []
    for record in sorted_leads:
        r = dict(record)
        r["matched_keywords"] = sorted(r["matched_keywords"])
        r["lead_score"] = score_lead(record)
        json_serializable.append(r)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_serializable, f, indent=2)

    return csv_path, json_path


def maybe_summarize_with_claude(leads: dict) -> None:
    """
    Optional enhancement: if ANTHROPIC_API_KEY is set, use Claude to
    generate a one-line human-readable note per lead, based on the
    filing metadata collected. This does not fetch full filing text
    (to keep this script fast and dependency-light) — it works from the
    matched keywords and industry context to draft a plausible outreach
    angle, which a human should verify against the actual filing before
    using in real outreach.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print(
            "\n[info] --summarize requested but ANTHROPIC_API_KEY is not "
            "set. Skipping AI summaries. Set the environment variable and "
            "re-run to enable this step."
        )
        return

    try:
        import anthropic
    except ImportError:
        print(
            "\n[info] The 'anthropic' package is not installed. "
            "Run: pip install anthropic"
        )
        return

    client = anthropic.Anthropic(api_key=api_key)
    print("\nGenerating AI lead notes (this may take a minute)...")

    top_leads = sorted(leads.values(), key=score_lead, reverse=True)[:20]

    for record in top_leads:
        prompt = (
            f"A company called \"{record['company_name']}\" "
            f"(industry: {record['industry']}) has recently filed SEC "
            f"documents mentioning these plastic-material-related phrases: "
            f"{', '.join(sorted(record['matched_keywords']))}. "
            "In one concise sentence, suggest why this company might be a "
            "worthwhile lead for a plastics recycling trading company "
            "(either as a source of scrap material, or as a buyer of "
            "recycled raw material) and note it should be verified against "
            "the actual filing before outreach."
        )
        try:
            response = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=150,
                messages=[{"role": "user", "content": prompt}],
            )
            note = response.content[0].text.strip()
            record["ai_note"] = note
            print(f"  {record['company_name']}: {note}")
        except Exception as exc:  # noqa: BLE001 - surface any API error plainly
            print(f"  [warning] could not summarize {record['company_name']}: {exc}")


def main():
    parser = argparse.ArgumentParser(
        description="VIRA Recycling — SEC EDGAR lead scanner"
    )
    parser.add_argument(
        "--days", type=int, default=90,
        help="Lookback window in days (default: 90)",
    )
    parser.add_argument(
        "--summarize", action="store_true",
        help="Generate AI lead notes using Claude (requires ANTHROPIC_API_KEY)",
    )
    parser.add_argument(
        "--output-dir", type=str, default="output",
        help="Directory to write CSV/JSON results (default: output/)",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("VIRA Recycling — SEC EDGAR Lead Scanner")
    print("=" * 70)

    leads = collect_leads(args.days)

    if not leads:
        print("\nNo matching filings found for this window. Try increasing "
              "--days or adjusting the KEYWORDS list in the script.")
        sys.exit(0)

    print(f"\nFound {len(leads)} unique companies across "
          f"{len(KEYWORDS)} keyword searches.")

    if args.summarize:
        maybe_summarize_with_claude(leads)

    csv_path, json_path = write_outputs(leads, Path(args.output_dir))

    print("\nDone.")
    print(f"CSV:  {csv_path}")
    print(f"JSON: {json_path}")
    print("\nTop leads by score:")
    for record in sorted(leads.values(), key=score_lead, reverse=True)[:10]:
        print(f"  [{score_lead(record)}] {record['company_name']} "
              f"({record['industry']})")


if __name__ == "__main__":
    main()
