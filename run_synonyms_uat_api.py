#!/usr/bin/env python3
"""Run synonyms.json queries against UAT Workers search API; save titles page-by-page (capped)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://search-api-wurthbaer-uat.search-villvay.workers.dev/search"
IN_PATH = Path(__file__).resolve().parent / "synonyms.json"
OUT_PATH = Path(__file__).resolve().parent / "synonyms_uat_search_api_results.json"

# Match earlier project automation: first N pages per query (avoid thousands of requests per query).
MAX_PAGES_PER_QUERY = 4
PAGE_SIZE_PARAM = 24
REQUEST_TIMEOUT_S = 60
MAX_RETRIES = 3
RETRY_SLEEP_S = 2.0
PAGE_DELAY_S = 0.12

HEADERS = {
    "accept": "*/*",
    "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
    "origin": "https://uat-search-baersupply.vercel.app",
    "referer": "https://uat-search-baersupply.vercel.app/",
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
    ),
}


def product_title(p: dict) -> str:
    t = (p.get("primaryProductTitle") or p.get("productTitle") or "").strip()
    return t


def fetch_page(query: str, page: int) -> dict:
    params = {
        "page": str(page),
        "query": query,
        "isFilterByBrand": "false",
        "pageSize": str(PAGE_SIZE_PARAM),
    }
    url = f"{BASE_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS, method="GET")
    last_err: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_SLEEP_S * attempt)
            else:
                raise last_err
    raise RuntimeError("unreachable")


def titles_for_query(query: str) -> tuple[list[str], dict]:
    """Return flat ordered titles and per-query stats."""
    all_titles: list[str] = []
    pages_fetched = 0
    reported_total: int | None = None
    reported_total_pages: int | None = None
    reported_page_size: int | None = None

    for page in range(1, MAX_PAGES_PER_QUERY + 1):
        data = fetch_page(query, page)
        summary = data.get("summary") or {}
        if reported_total is None and summary.get("total") is not None:
            reported_total = int(summary["total"])
        if reported_total_pages is None and summary.get("totalPages") is not None:
            reported_total_pages = int(summary["totalPages"])
        if reported_page_size is None and summary.get("pageSize") is not None:
            reported_page_size = int(summary["pageSize"])

        results = data.get("results") or {}
        if isinstance(results, list):
            products = results
        else:
            products = results.get("products") or []

        page_titles = []
        for p in products:
            if not isinstance(p, dict):
                continue
            t = product_title(p)
            if t:
                page_titles.append(t)

        if not page_titles:
            break

        all_titles.extend(page_titles)
        pages_fetched = page
        time.sleep(PAGE_DELAY_S)

        if reported_total_pages is not None and page >= reported_total_pages:
            break

    stats = {
        "reported_total_products": reported_total,
        "reported_total_pages": reported_total_pages,
        "reported_page_size": reported_page_size,
        "pages_fetched": pages_fetched,
        "titles_returned": len(all_titles),
    }
    return all_titles, stats


def main() -> None:
    input_obj = json.loads(IN_PATH.read_text(encoding="utf-8"))
    if not isinstance(input_obj, list):
        raise SystemExit("synonyms.json must be a JSON array")

    rows_out = []
    for idx, row in enumerate(input_obj, start=1):
        if not isinstance(row, dict):
            continue
        q = str(row.get("query", "")).strip()
        expected = row.get("expected_output")
        if not q:
            continue
        if not isinstance(expected, list):
            expected = []

        print(f"[{idx}/{len(input_obj)}] {q}", flush=True)
        titles, stats = titles_for_query(q)
        rows_out.append(
            {
                "query": q,
                "expected_output": expected,
                "actual_output": titles,
                "api_stats": stats,
            }
        )

    payload = {
        "meta": {
            "input": str(IN_PATH),
            "api_base": BASE_URL,
            "max_pages_per_query": MAX_PAGES_PER_QUERY,
            "page_size_query_param": PAGE_SIZE_PARAM,
            "note": "Product titles from primaryProductTitle (fallback productTitle), order as returned by API pages.",
        },
        "results": rows_out,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({len(rows_out)} queries)", flush=True)


if __name__ == "__main__":
    main()
