#!/usr/bin/env python3
"""Watch the United Charity Berlin Marathon 2027 page and push an ntfy alert.

Usage:
  python berlin_watch.py --test   send a test notification
  python berlin_watch.py --once   check once and print what it sees
  python berlin_watch.py --cloud  one scheduled check (GitHub Actions)
  python berlin_watch.py          run continuously (weekdays, UK hours)
"""
import os
import random
import re
import sys
import time
import urllib.request
from datetime import datetime, time as clock
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

URL = "https://www.unitedcharity.de/en/Auctions/Berlin-Marathon-2027"
TOPIC = os.environ.get("NTFY_TOPIC", "CHANGE-ME")
INTERVAL = 60                      # seconds between checks
START, END = clock(7, 55), clock(16, 15)
UK = ZoneInfo("Europe/London")

STOCK = re.compile(r"(?:still in stock|noch auf lager)\s*:?\s*(\d+)", re.I)
BUY = re.compile(r"^\s*(buy( it)? now|buy immediately|immediate purchase|"
                 r"instant buy|sofort[ -]?kauf(en)?|jetzt kaufen)\b", re.I)


def notify(title, message, priority="urgent"):
    req = urllib.request.Request(
        f"https://ntfy.sh/{TOPIC}",
        data=message.encode("utf-8"),
        headers={"Title": title, "Priority": priority,
                 "Click": URL, "Tags": "runner"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).close()
    except Exception as e:
        print("Notification failed:", e)


def check(browser):
    """Return (stock number or None, active buy button found)."""
    context = browser.new_context(locale="en-GB")
    try:
        page = context.new_page()
        response = page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        if response is None or response.status >= 400:
            raise RuntimeError(f"HTTP {response.status if response else '?'}")
        page.wait_for_timeout(4000)  # let JavaScript render
        text = page.inner_text("body")
        with open("last_page.txt", "w", encoding="utf-8") as f:
            f.write(text)
        match = STOCK.search(text)
        buy = False
        for el in page.locator(
                "a, button, input[type=submit], input[type=button]").all():
            if not el.is_visible() or not el.is_enabled():
                continue
            label = el.get_attribute("value") or el.inner_text()
            if BUY.search(label or ""):
                buy = True
                break
        return (int(match.group(1)) if match else None), buy
    finally:
        context.close()


def main():
    if TOPIC == "CHANGE-ME":
        sys.exit("Set NTFY_TOPIC (or edit TOPIC) first.")
    if "--test" in sys.argv:
        notify("Test alert", "Tap to open the marathon page.")
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        if "--once" in sys.argv:
            stock, buy = check(browser)
            print(f"stock={stock} buy_button={buy}")
            return

        if "--cloud" in sys.argv:
            now = datetime.now(UK)
            if now.weekday() >= 5 or not START <= now.time() <= END:
                print("Outside monitoring hours")
                return
            stock, buy = check(browser)
            print(f"stock={stock} buy_button={buy}")
            if (stock or 0) > 0 or buy:
                notify("BERLIN ENTRIES AVAILABLE",
                       f"Stock: {stock}, buy button: {buy}. Tap now!")
            elif stock is None:
                with open("last_page.txt", encoding="utf-8") as f:
                    print(f.read()[:3000])
                sys.exit("Stock text not found - check the page")
            return

        failures, heartbeat = 0, None
        while True:
            now = datetime.now(UK)
            if now.weekday() >= 5 or not START <= now.time() <= END:
                time.sleep(60)
                continue
            if heartbeat != now.date():
                notify("Monitor running", "Watching today.", "low")
                heartbeat = now.date()
            try:
                if not browser.is_connected():
                    browser = p.chromium.launch(headless=True)
                stock, buy = check(browser)
                print(f"{now:%a %H:%M:%S} stock={stock} buy={buy}", flush=True)
                if (stock or 0) > 0 or buy:
                    notify("BERLIN ENTRIES AVAILABLE",
                           f"Stock: {stock}, buy button: {buy}. Tap now!")
                if stock is None and not buy:
                    raise RuntimeError("stock text not found on page")
                failures = 0
            except Exception as e:
                failures += 1
                print("Check failed:", e, flush=True)
                if failures == 3 or failures % 60 == 0:
                    notify("Monitor problem - check the page",
                           f"{failures} failed checks: {e}"[:300], "high")
            time.sleep(INTERVAL + random.uniform(0, 15))


if __name__ == "__main__":
    main()
