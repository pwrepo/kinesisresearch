#!/usr/bin/env python3
"""Fetch daily trading volume and market value for the three gold tokens and
write content/liquidity.json, which the overview's liquidity chart is built from.

Source: CoinGecko's public API (no key needed, rate-limited).

Usage:  python3 site/fetch_liquidity.py [--as-of YYYY-MM-DD]

--as-of is the last day the chart covers. It defaults to the latest complete
day. Pass the research date to keep the chart in step with the report.
"""
from __future__ import annotations

import datetime
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "content" / "liquidity.json"

COINS = [("xaut", "tether-gold"), ("paxg", "pax-gold"), ("kau", "kinesis-gold")]
API = "https://api.coingecko.com/api/v3/coins/%s/market_chart?vs_currency=usd&days=90&interval=daily"
KEEP_DAYS = 60
WINDOW_DAYS = 30


def fetch(coin_id: str) -> dict:
    request = urllib.request.Request(API % coin_id, headers={"Accept": "application/json", "User-Agent": "research-site-build/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def daily_rows(data: dict) -> list:
    """[[day, volume, market value]] for complete days.

    CoinGecko stamps each daily point at 00:00 UTC and it covers the 24 hours
    before that, so the point is filed under the previous calendar day. The
    final point is the live, partial day and is dropped.
    """
    rows = []
    for (stamp, volume), (_, market_cap) in zip(data["total_volumes"], data["market_caps"]):
        moment = datetime.datetime.utcfromtimestamp(stamp / 1000)
        if moment.hour or moment.minute or moment.second:
            continue
        day = (moment - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        rows.append([day, round(volume), round(market_cap)])
    return rows


def main(argv) -> int:
    as_of = None
    if len(argv) == 3 and argv[1] == "--as-of":
        as_of = argv[2]
    elif len(argv) != 1:
        print(__doc__)
        return 2

    coins = []
    for n, (key, coin_id) in enumerate(COINS):
        if n:
            time.sleep(3)  # stay well inside the public rate limit
        rows = daily_rows(fetch(coin_id))
        days = [row[0] for row in rows]
        end = as_of or days[-1]
        if end not in days:
            print("ERROR: %s has no data for %s (it covers %s to %s)" % (coin_id, end, days[0], days[-1]))
            return 1
        last = days.index(end)
        if last + 1 < WINDOW_DAYS:
            print("ERROR: %s has fewer than %d days of data before %s" % (coin_id, WINDOW_DAYS, end))
            return 1
        as_of = end
        coins.append({"key": key, "id": coin_id, "days": rows[max(0, last + 1 - KEEP_DAYS) : last + 1]})
        print("%s: %d days to %s" % (coin_id, len(coins[-1]["days"]), end))

    document = {
        "source": "CoinGecko",
        "source_url": "https://www.coingecko.com/",
        "retrieved": datetime.datetime.utcnow().strftime("%Y-%m-%d"),
        "as_of": as_of,
        "window_days": WINDOW_DAYS,
        "columns": ["day", "volume_usd", "market_value_usd"],
        "coins": coins,
    }
    OUT.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    print("wrote %s" % OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
