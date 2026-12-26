"""
The exchange rates of the day, to compare prices written in several currencies.

They are asked for only when a reader chooses a currency, and once a day at most.
"""

import json
import logging
import time

import requests

from .files import own_folder

logger = logging.getLogger(__name__)

SOURCE = "https://open.er-api.com/v6/latest/EUR"  # open access, updated once a day
DAY = 24 * 3600


def exchange_rates() -> dict:
    """What one euro is worth, as {"date": "2026-12-26", "rates": {"USD": 1.17, ...}}, or None if nobody knows"""
    file = own_folder() / "rates.json"
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
        if time.time() - known["read"] < DAY:
            return known
    except (OSError, ValueError, KeyError, TypeError):
        known = None
    try:
        answer = requests.get(SOURCE, timeout=(8, 12))
        answer.raise_for_status()
        data = answer.json()
        rates = {str(code): float(rate) for code, rate in data["rates"].items() if float(rate) > 0}
        day = time.strftime("%Y-%m-%d", time.gmtime(data["time_last_update_unix"]))
        known = {"date": day, "rates": rates, "read": time.time()}
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"The exchange rates cannot be read: {e}")
        return known  # those of another day are better than nothing, and their date is said
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(known), encoding="utf-8")
    except OSError as e:
        logger.debug(e)
    return known
