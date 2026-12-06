import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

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
TIMEOUT = 25
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
ID_RE = re.compile(r"(\d{6,})")

def load_seen():
    if not SEEN_FILE.exists():
        return set()
    try:
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()

def save_seen(ids):
    SEEN_FILE.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=2), encoding="utf-8")

def clean(text):
    return re.sub(r"\s+", " ", (text or "")).strip()

def parse_price(text):
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)\s*€", text or "")
    if not m:
        m = re.search(r"€\s*(\d+(?:[.,]\d{1,2})?)", text or "")
    return (m.group(1).replace(",", ".") + " €") if m else "Не указана"

def listing_id(url):
    m = ID_RE.search(url)
    return m.group(1) if m else None

def extract_price(card):
    for node in card.select("[class*=price], [class*=Price], meta[itemprop=price]"):
        value = node.get("content") or node.get_text(" ", strip=True)
        price = parse_price(value)
        if price != "Не указана":
            return price
    return parse_price(card.get_text(" ", strip=True))

def extract_image(card, base_url):
    img = card.select_one("img")
    if img:
        src = img.get("src") or img.get("data-src")
        if src:
            return urljoin(base_url, src)
    meta = card.select_one('meta[property="og:image"]')
    return urljoin(base_url, meta["content"]) if meta and meta.get("content") else None

def parse_page(html, seller, page_url):
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    for a in soup.select("a[href]"):
        href = urljoin(page_url, a.get("href", ""))
        aid = listing_id(href)
        text = clean(a.get_text(" ", strip=True))
        if not aid or aid in result or KEYWORD not in text.lower():
            continue
        result[aid] = {
            "id": aid,
            "title": text or "Osta.ee embleem",
            "seller": seller,
            "price": extract_price(a),
            "url": href,
            "image": extract_image(a, page_url),
        }
    return result

def fetch_seller(seller, url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return parse_page(r.text, seller, r.url)

def esc(text):
    return str(text).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace('"',"&quot;")

def send_telegram(token, chat_id, item):
    caption = (
        "🔔 <b>Новая эмблема на Osta.ee</b>\n\n"
        + "<b>" + esc(item["title"]) + "</b>\n"
        + "👤 Продавец: " + esc(item["seller"]) + "\n"
        + "💶 Цена: " + esc(item["price"]) + "\n"
        + '🔗 <a href="' + item["url"] + '">Открыть объявление</a>'
    )
    if item.get("image"):
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            data={"chat_id": chat_id, "photo": item["image"], "caption": caption, "parse_mode": "HTML"},
            timeout=TIMEOUT,
        )
        if r.ok:
            return
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": caption, "parse_mode": "HTML"},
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
            print(f"{seller}: {len(items)}")
        except Exception as exc:
            failures.append(f"{seller}: {exc}")
            print(f"{seller}: ERROR {exc}")
    if not all_items:
        if failures:
            raise RuntimeError("Osta.ee check failed: " + "; ".join(failures))
        save_seen(seen)
        return
    new_items = [item for item_id, item in all_items.items() if item_id not in seen]
    for item in new_items:
        send_telegram(token, chat_id, item)
        seen.add(item["id"])
    seen.update(all_items.keys())
    save_seen(seen)
    if failures:
        print("Some sellers failed:", "; ".join(failures))
    print(f"Found {len(all_items)}, new {len(new_items)}")

if __name__ == "__main__":
    main()
