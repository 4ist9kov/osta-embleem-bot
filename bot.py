import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

SELLERS = {
    "erika2904": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=erika2904",
    "poiss123": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=poiss123",
    "Roobik": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Roobik",
    "Teadjamees": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Teadjamees",
    "Moment7": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Moment7",
}

KEYWORD = "embleem"
SEEN_FILE = Path("seen.json")
TIMEOUT = 40
ID_RE = re.compile(r"(\d{6,})")
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://(?:www\.)?osta\.ee/[^)]+?-?(\d{6,})\.html[^)]*)\)")
PRICE_RE = re.compile(r"(\d+(?:[.,]\d{1,2})?)\s*€|€\s*(\d+(?:[.,]\d{1,2})?)", re.I)

HEADERS = {
    "User-Agent": "Mozilla/5.0 OstaEmbleemMonitor/1.0"
}

def load_seen():
    if not SEEN_FILE.exists():
        return set()
    try:
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()

def save_seen(ids):
    SEEN_FILE.write_text(
        json.dumps(sorted(ids), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

def parse_price(text):
    m = PRICE_RE.search(text or "")
    if not m:
        return "Не указана"
    value = m.group(1) or m.group(2)
    return value.replace(",", ".") + " €"

def fetch_reader(url):
    # Jina Reader fetches the public page server-side, avoiding Osta.ee's
    # 403 response to GitHub-hosted runners.
    reader_url = "https://r.jina.ai/" + url
    r = requests.get(reader_url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r.text

def parse_reader(markdown, seller):
    lines = markdown.splitlines()
    result = {}

    for i, line in enumerate(lines):
        match = LINK_RE.search(line)
        if not match:
            continue

        title = re.sub(r"\s+", " ", match.group(1)).strip()
        url = match.group(2)
        item_id = match.group(3)

        if KEYWORD not in title.lower():
            # Only titles containing "embleem" are relevant.
            continue

        block = "\n".join(lines[i:i + 8])
        price = parse_price(block)

        image = None
        for candidate in lines[i:i + 8]:
            img_match = re.search(r"!\[[^\]]*\]\((https?://[^)]+)\)", candidate)
            if img_match:
                image = img_match.group(1)
                break

        result[item_id] = {
            "id": item_id,
            "title": title,
            "seller": seller,
            "price": price,
            "url": url,
            "image": image,
        }

    return result

def fetch_seller(seller, url):
    markdown = fetch_reader(url)
    items = parse_reader(markdown, seller)

    if not items:
        # A successful but empty page is suspicious. Do not silently interpret
        # a parser change as "there are no auctions".
        lowered = markdown.lower()
        if "osta.ee" not in lowered:
            raise RuntimeError("Reader returned unexpected content")
        if KEYWORD not in lowered:
            return {}
    return items

def esc(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )

def send_telegram(token, chat_id, item):
    caption = (
        "🔔 <b>Новая эмблема на Osta.ee</b>\n\n"
        f"<b>{esc(item['title'])}</b>\n"
        f"👤 Продавец: {esc(item['seller'])}\n"
        f"💶 Цена: {esc(item['price'])}\n"
        f'🔗 <a href="{item["url"]}">Открыть объявление</a>'
    )

    if item.get("image"):
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            data={
                "chat_id": chat_id,
                "photo": item["image"],
                "caption": caption,
                "parse_mode": "HTML",
            },
            timeout=TIMEOUT,
        )
        if r.ok:
            return

    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=TIMEOUT,
    )
    r.raise_for_status()

def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        sys.exit("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    seen = load_seen()
    all_items = {}
    failures = []

    for seller, url in SELLERS.items():
        try:
            items = fetch_seller(seller, url)
            all_items.update(items)
            print(f"{seller}: {len(items)} matching listings")
        except Exception as exc:
            failures.append(f"{seller}: {exc}")
            print(f"{seller}: ERROR {exc}")

    # Never treat a total failure as an empty result.
    if not all_items:
        if failures:
            raise RuntimeError(
                "All Osta.ee checks failed: " + "; ".join(failures)
            )
        save_seen(seen)
        print("No matching listings found.")
        return

    new_items = [
        item for item_id, item in all_items.items()
        if item_id not in seen
    ]

    for item in new_items:
        send_telegram(token, chat_id, item)
        seen.add(item["id"])

    seen.update(all_items.keys())
    save_seen(seen)

    if failures:
        print("Some seller pages failed: " + "; ".join(failures))

    print(
        f"Found {len(all_items)} matching listings; "
        f"new: {len(new_items)}"
    )

if __name__ == "__main__":
    main()
