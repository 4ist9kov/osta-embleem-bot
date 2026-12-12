import json
import os
import re
import sys
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse
from bs4 import BeautifulSoup

import requests

DEFAULT_SELLERS = {
    "erika2904": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=erika2904",
    "poiss123": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=poiss123",
    "Roobik": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Roobik",
    "Teadjamees": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Teadjamees",
    "Moment7": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Moment7",
    "Vanakraami kokkuost": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Vanakraami%20kokkuost",
    "nsfrancis": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=nsfrancis",
    "RaulKuld": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=RaulKuld",
    "muefasa": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=muefasa",
    "aivarmägi": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=aivarmägi",
}

TITLE_EMBLEM_TERMS = (
    "embleem",
    "käiseembleem",
    "rinnaembleem",
)


EXCLUDED_TERMS = [
    "vene", "venemaa", "vene armee", "venemerevägi", "vene sõjavägi",
    "nõukogu", "nõukogude", "nsvl", "ussr", "soviet",
    "россия", "россий", "ссср", "советский", "советская", "советские",
]


# Site-wide search terms for Estonian military insignia.
SITE_SEARCH_TERMS = [
    "embleem",
    "kaitsevägi",
    "kaitsevae",
    "kaitseliit",
    "kaitseliidu",
    "eesti kaitsevägi",
    "eesti kaitsevae",
    "sõjavägi",
    "sõjaväe",
    "ohvitseri",
    "ohvitser",
    "õhuvägi",
    "merevägi",
    "jalavägi",
    "pioneeripataljon",
    "scoutspataljon",
    "luurekeskus",
    "suurtüki",
    "sõdur",
    "siil",
    "ekv",
]

MILITARY_KEYWORDS = [
    "kaitsevägi",
    "kaitsevae",
    "kaitseliit",
    "kaitseliidu",
    "eesti kaitsevägi",
    "eesti kaitsevae",
    "sõjavägi",
    "sõjaväe",
    "ohvitseri",
    "ohvitser",
    "õhuvägi",
    "õhuväe",
    "merevägi",
    "mereväe",
    "jalavägi",
    "jalaväe",
    "pioneeripataljon",
    "scoutspataljon",
    "luurekeskus",
    "suurtüki",
    "sõdur",
    "ekv",
    "kaitse",
]

SEEN_FILE = Path("seen.json")
ITEMS_FILE = Path("items.json")
SELLERS_FILE = Path("sellers.json")
UPDATE_FILE = Path("update_offset.txt")
STATE_FILE = Path("user_state.json")
TIMEOUT = 40
SALE_TYPE_VERSION = 2
JINA_MIN_INTERVAL = 4.0
JINA_RETRIES = 3
JINA_RETRY_BASE = 8.0
READER_CACHE_SECONDS = 45
_reader_last_request = 0.0
_reader_cache = {}
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://(?:www\.)?osta\.ee/[^)\s]*?(\d{6,})(?:\.html)?[^)]*)\)", re.I)
PRICE_RE = re.compile(r"(\d+(?:[.,]\d{1,2})?)\s*€|€\s*(\d+(?:[.,]\d{1,2})?)", re.I)

HEADERS = {"User-Agent": "Mozilla/5.0 OstaEmbleemMonitor/1.0"}


def load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_seen():
    return set(load_json(SEEN_FILE, []))


def save_seen(ids):
    save_json(SEEN_FILE, sorted(ids))


def load_items():
    data = load_json(ITEMS_FILE, {})
    return data if isinstance(data, dict) else {}


def save_items(items):
    save_json(ITEMS_FILE, items)


def load_sellers():
    data = load_json(SELLERS_FILE, DEFAULT_SELLERS)
    if not isinstance(data, dict) or not data:
        return dict(DEFAULT_SELLERS)
    return data


def save_sellers(sellers):
    save_json(SELLERS_FILE, sellers)


def load_offset():
    if not UPDATE_FILE.exists():
        return 0
    try:
        return int(UPDATE_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def save_offset(offset):
    UPDATE_FILE.write_text(str(offset), encoding="utf-8")


def load_state():
    data = load_json(STATE_FILE, {})
    return data if isinstance(data, dict) else {}


def save_state(state):
    save_json(STATE_FILE, state)


def seller_url(username):
    return (
        "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D="
        + quote(username, safe="")
    )


def normalize_username(value):
    value = value.strip()
    if not value:
        return ""
    if value.startswith("@"):
        value = value[1:]
    if "osta.ee" in value:
        match = re.search(r"seller(?:%5D|\])=([^&#]+)", value, re.I)
        if match:
            value = match.group(1)
    return value.strip()


def parse_price(text):
    match = PRICE_RE.search(text or "")
    if not match:
        return "Не указана"
    value = match.group(1) or match.group(2)
    return value.replace(",", ".") + " €"


def parse_listing_price(markdown, title_start, block_end):
    # Price is rendered below the current listing title. Never inspect text
    # before the title, because that belongs to the previous card.
    region = markdown[title_start:block_end]
    match = PRICE_RE.search(region or "")
    if not match:
        return "Не указана"
    value = match.group(1) or match.group(2)
    return value.replace(",", ".") + " €"



def fetch_reader(url, html=False):
    cache_key = (url, html)
    global _reader_last_request

    now = time.time()
    cached = _reader_cache.get(cache_key)
    if cached and now - cached["time"] < READER_CACHE_SECONDS:
        return cached["text"]

    last_error = None

    for attempt in range(JINA_RETRIES):
        wait_for = JINA_MIN_INTERVAL - (time.time() - _reader_last_request)
        if wait_for > 0:
            time.sleep(wait_for)

        try:
            response = requests.get(
                "https://r.jina.ai/" + url,
                headers={**HEADERS, **({'X-Respond-With': 'html'} if html else {})},
                timeout=TIMEOUT,
            )
            _reader_last_request = time.time()

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = max(
                        JINA_RETRY_BASE * (2 ** attempt),
                        float(retry_after or 0),
                    )
                except ValueError:
                    delay = JINA_RETRY_BASE * (2 ** attempt)

                print(
                    "Jina rate limit (429):",
                    url,
                    f"retrying in {delay:.1f}s",
                )
                time.sleep(delay)
                continue

            response.raise_for_status()
            text = response.text
            _reader_cache[cache_key] = {
                "time": time.time(),
                "text": text,
            }
            return text

        except Exception as exc:
            last_error = exc
            if attempt + 1 < JINA_RETRIES:
                delay = JINA_RETRY_BASE * (2 ** attempt)
                print(
                    "Jina request failed:",
                    url,
                    type(exc).__name__,
                    f"retrying in {delay:.1f}s",
                )
                time.sleep(delay)

    raise last_error or RuntimeError("Jina Reader request failed")


def is_emblem_title(title):
    text = re.sub(r"\s+", " ", title or "").casefold()
    return any(term in text for term in TITLE_EMBLEM_TERMS)


def parse_reader(markdown, seller):
    # Split on ALL product headings before filtering, never on emblem headings only.
    headings = list(re.finditer(r"(?m)^### \[([^\n]+?)\]\((https?://(?:www\.)?osta\.ee/[^)\s]+?-(\d+)\.html)\)\s*$", markdown))
    images = {}
    for m in re.finditer(r"!\[[^\n]*?\]\((https?://img-osta\.ee/[^)\s]+)\)\]\((https?://(?:www\.)?osta\.ee/[^)\s]+?-(\d+)\.html)\)", markdown):
        images[m.group(3)] = m.group(1)
    result = {}
    for i, m in enumerate(headings):
        title, url, item_id = m.groups()
        if not is_emblem_title(title) or any(t in title.casefold() for t in EXCLUDED_TERMS):
            continue
        block = markdown[m.end():headings[i+1].start() if i+1 < len(headings) else len(markdown)]
        block = re.split(r"(?m)^\s*\*\s+\[!\[", block, maxsplit=1)[0]
        if re.search(r"(?m)^\s*Lõppenud\s*$", block):
            continue
        price = re.search(r"(?m)^\s*(\d+(?:[.,]\d{1,2})?)\s*(?:€|EUR)(?=\s|$)", block)
        result[item_id] = dict(id=item_id, title=title, seller=seller, url=url,
            image=images.get(item_id), price=price.group(1).replace(",", ".")+" €" if price else "Не указана",
            sale_type="Не удалось определить", ends_at=None, sale_type_version=3)
    return result


def search_site(term):
    # Osta.ee has a public search page. The Reader proxy avoids the 403
    # returned to GitHub-hosted runners by the site.
    search_url = (
        "https://www.osta.ee/index.php?fuseaction=search.search"
        "&q%5Bq%5D=" + quote(term, safe="")
        + "&q%5Bshow_items%5D=1&q%5Bshow_shop%5D=1&q%5Btype%5D=all"
    )
    markdown = fetch_reader(search_url)
    return parse_search_results(markdown)


def parse_search_results(markdown):
    items = parse_reader(markdown, "Osta.ee")
    return items


def extract_seller_from_block(block):
    text = re.sub(r"\s+", " ", block or "").strip()

    # Search result cards can render the seller name without a stable label.
    # Prefer the known seller list so supplemental discovery can map listings
    # back to the user's tracked sellers.
    for seller_name in load_sellers().keys():
        if seller_name.casefold() in text.casefold():
            return seller_name

    match = re.search(
        r"(?:Müüja|Seller|Продавец)\s*[:|]\s*([^\n|\r]+)",
        block or "",
        re.I,
    )
    if not match:
        return None

    value = re.sub(r"\s+", " ", match.group(1)).strip()
    value = re.sub(r"[\[\]()*]+", "", value).strip()
    return value or None




def fetch_supplemental_emblems():
    try:
        items = search_site("embleem")
        print(f"supplemental:embleem: {len(items)} listings")
        return items
    except Exception as exc:
        print(f"supplemental:embleem: ERROR {exc}")
        return {}


def fetch_site_searches():
    result = {}
    failures = []
    for term in SITE_SEARCH_TERMS:
        try:
            items = search_site(term)
            result.update(items)
            print(f"site:{term}: {len(items)}")
        except Exception as exc:
            failures.append(f"{term}: {exc}")
            print(f"site:{term}: ERROR {exc}")
    return result, failures

def detect_sale_type(markdown):
    text = re.sub(r"\s+", " ", (markdown or "")).casefold()

    auction_signals = [
        "tee pakkumine oksjonil",
        "tee pakkumine",
        "oksjonil",
        "oksjon",
        "sinu pakkumine",
        "pakkumise samm",
        "pakkumisi",
        "pakkumine",
        "alghind",
        "hetke hind",
        "pikenev lõpp",
        "viimati pakkus",
        "🔨",
    ]

    fixed_signals = [
        "buynow",
        "osta kohe",
        "ostakohe",
    ]

    # Any active bidding indicator wins.
    if any(signal in text for signal in auction_signals):
        return "Аукцион"

    if any(signal in text for signal in fixed_signals):
        return "Без аукциона"

    return "Не удалось определить"


def parse_end_time(markdown):
    relative = re.search(
        r"(?:Lõpuni(?:\s+aega)?|Ends in)\s*[:|]?\s*"
        r"(?:(\d+)\s*(?:päeva|päev|d)\s*)?"
        r"(?:(\d+)\s*(?:tundi|tund|h)\s*)?"
        r"(?:(\d+)\s*(?:minutit|minut|m)\s*)?"
        r"(?:(\d+)\s*(?:sekundit|sekund|s)\s*)?",
        markdown or "",
        re.I,
    )
    if relative and any(relative.groups()):
        try:
            days = int(relative.group(1) or 0)
            hours = int(relative.group(2) or 0)
            minutes = int(relative.group(3) or 0)
            seconds = int(relative.group(4) or 0)
            return (
                int(time.time())
                + days * 86400
                + hours * 3600
                + minutes * 60
                + seconds
            )
        except ValueError:
            pass

    patterns = [
        r"(?:Lõppkuupäev|Lõpu aeg|Lõpuaeg|Lõppeb|Lõpp)\s*[:|]\s*(?:\w+\s+)?(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?",
        r"(?:End time|End date)\s*[:|]\s*(?:\w+\s+)?(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?",
    ]

    for pattern in patterns:
        match = re.search(pattern, markdown or "", re.I)
        if not match:
            continue

        day, month, year, hour, minute, second = match.groups()
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            dt = datetime(
                int(year),
                int(month),
                int(day),
                int(hour),
                int(minute),
                int(second or 0),
                tzinfo=ZoneInfo("Europe/Tallinn"),
            )
            return int(dt.timestamp())
        except Exception:
            return None

    return None


def enrich_item_sale_type(item):
    try:
        markdown = fetch_reader(item["url"])
        if "Warning: Target URL returned error" in markdown:
            raise RuntimeError("Target page unavailable")
        # Only the main listing, not navigation or recommended products.
        heading = re.search(r"(?m)^# " + re.escape(item["title"]) + r"\s*$", markdown)
        if not heading:
            raise RuntimeError("Listing title not verified")
        block = markdown[heading.end():]
        price = re.search(r"(?im)^\|\s*Hetke hind:\s*\|\s*(\d+(?:[.,]\d{1,2})?)\s*(?:EUR|€)\s*\|", block)
        if price:
            item["sale_type"] = "Аукцион"
        else:
            price = re.search(r"(?im)^\|\s*Hind:\s*\|\s*(\d+(?:[.,]\d{1,2})?)\s*(?:EUR|€)\s*\|", block)
            if price and re.search(r"(?im)^\s*OstaKohe\s*$", block):
                item["sale_type"] = "Без аукциона"
            else:
                return item
        if item.get("price_source") != "html" or item.get("price") == "Не указана":
            item["price"] = price.group(1).replace(",", ".") + " €"
        end = re.search(r"Lõpuaeg:\s*(?:\w+\s+)?(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}:\d{2})", block)
        if end:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            item["ends_at"] = int(datetime.strptime(end.group(1), "%d.%m.%Y %H:%M:%S").replace(tzinfo=ZoneInfo("Europe/Tallinn")).timestamp())
        item["status"] = "Завершено" if item.get("ends_at") and item["ends_at"] <= time.time() else "Активно"
        item["detail_checked_at"] = time.time()
    except Exception as exc:
        print("Listing detail fetch failed:", item.get("id"), exc)
    return item


def parse_seller_html(html, seller):
    soup = BeautifulSoup(html, "html.parser")
    cards = [card for card in soup.select("figure.offer-thumb[data-seller]")
             if card.get("data-seller", "").casefold() == seller.casefold()]
    if not cards:
        raise RuntimeError("No seller HTML cards returned")
    items = {}
    for card in cards:
        title = card.get("data-bs-title", "").strip()
        if not is_emblem_title(title) or any(t in title.casefold() for t in EXCLUDED_TERMS):
            continue
        card_text = card.get_text(" ", strip=True)
        link = card.select_one("a.js-item-link[href]")
        if not link:
            continue
        url = urljoin("https://www.osta.ee/", link["href"])
        match = re.search(r"-(\d+)\.html$", urlparse(url).path)
        if not match or urlparse(url).hostname not in ("www.osta.ee", "osta.ee"):
            continue
        item_id = match.group(1)
        price = card.get("data-price", "").replace(",", ".")
        price = price + " €" if re.fullmatch(r"\d+(?:\.\d{1,2})?", price) else "Не указана"
        img = card.select_one(".offer-thumb__image img[src], .offer-thumb__image img[data-src]")
        image_url = None
        if img:
            image_url = img.get("src") or img.get("data-src")
            if not image_url:
                srcset = img.get("srcset", "")
                if srcset:
                    image_url = srcset.split(",")[-1].strip().split(" ")[0]
        sale_type = "Аукцион" if card.select_one(".fa-gavel") else ("Без аукциона" if re.search(r"(?i)OstaKohe", card_text) else "Не удалось определить")
        status = "Завершено" if "Lõppenud" in card_text.casefold() else "Активно"
        items[item_id] = dict(id=item_id, title=title, seller=seller, url=url,
            image=image_url, price=price, sale_type=sale_type, status=status,
            ends_at=None, sale_type_version=4, price_source="html")
    return items


def fetch_seller(seller, url):
    html = fetch_reader(url, html=True)
    if "Warning: Target URL returned error" in html:
        raise RuntimeError("Seller page unavailable")
    return parse_seller_html(html, seller)


def esc(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def clear_screen(token, chat_id):
    state = load_state()
    old_message_id = state.get("screen_message_id")
    old_chat_id = state.get("screen_chat_id", chat_id)
    if old_message_id:
        try:
            telegram_api(
                token,
                "deleteMessage",
                {
                    "chat_id": old_chat_id,
                    "message_id": old_message_id,
                },
            )
        except Exception as exc:
            print("Screen delete failed:", exc)
    state["screen_message_id"] = None
    state["screen_chat_id"] = chat_id
    save_state(state)


def remember_screen(message_id, chat_id):
    state = load_state()
    state["screen_message_id"] = message_id
    state["screen_chat_id"] = chat_id
    save_state(state)


def send_screen_text(token, chat_id, text, keyboard=None):
    clear_screen(token, chat_id)
    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }
    if keyboard is not None:
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    result = telegram_api(token, "sendMessage", data)
    message_id = result["result"]["message_id"]
    remember_screen(message_id, chat_id)
    return message_id


def send_screen_photo(token, chat_id, photo, caption, keyboard=None):
    clear_screen(token, chat_id)
    data = {
        "chat_id": chat_id,
        "photo": photo,
        "caption": caption,
        "parse_mode": "HTML",
    }
    if keyboard is not None:
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    result = telegram_api(token, "sendPhoto", data)
    message_id = result["result"]["message_id"]
    remember_screen(message_id, chat_id)
    return message_id


def telegram_api(token, method, data=None):
    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data or {},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {payload}")
    return payload


WEB_APP_URL = os.environ.get(
    "WEB_APP_URL",
    "https://osta-embleem-monitor-4ist9kov.fly.dev/",
)


def main_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "🚀 Открыть каталог", "web_app": {"url": WEB_APP_URL}}],
            [{"text": "📋 Список эмблем", "callback_data": "list:0"}],
            [{"text": "🔎 Поиск по всему Osta.ee", "callback_data": "site_search"}],
            [
                {"text": "➕ Добавить продавца", "callback_data": "add_seller"},
                {"text": "➖ Удалить продавца", "callback_data": "remove_seller"},
            ],
            [{"text": "👥 Мои продавцы", "callback_data": "sellers"}],
            [{"text": "🔄 Обновить список", "callback_data": "refresh"}],
        ]
    }


def send_main_menu(token, chat_id):
    text = (
        "🤖 <b>Osta Embleem Bot</b>\n\n"
        "Здесь можно смотреть эмблемы и управлять продавцами.\n\n"
        "Добавить нового продавца можно прямо здесь — просто напиши его имя."
    )
    send_screen_text(token, chat_id, text, main_keyboard())


def send_sellers(token, chat_id, sellers):
    names = "\n".join(
        f"{i + 1}. <code>{esc(name)}</code>"
        for i, name in enumerate(sorted(sellers))
    )
    text = (
        f"👥 <b>Отслеживаемые продавцы: {len(sellers)}</b>\n\n"
        f"{names}"
    )
    keyboard = {
        "inline_keyboard": [
            [{"text": "➕ Добавить", "callback_data": "add_seller"}],
            [{"text": "➖ Удалить", "callback_data": "remove_seller"}],
            [{"text": "🏠 Меню", "callback_data": "menu"}],
        ]
    }
    send_screen_text(token, chat_id, text, keyboard)


def send_add_prompt(token, chat_id):
    text = (
        "➕ <b>Добавление продавца</b>\n\n"
        "Напиши username продавца Osta.ee.\n"
        "Например:\n"
        "<code>newuser123</code>\n\n"
        "Можно также прислать ссылку на его страницу продавца."
    )
    keyboard = {
        "inline_keyboard": [[
            {"text": "❌ Отмена", "callback_data": "menu"}
        ]]
    }
    send_screen_text(token, chat_id, text, keyboard)


def send_remove_prompt(token, chat_id, sellers):
    rows = []
    for name in sorted(sellers):
        rows.append([
            {"text": f"❌ {name}", "callback_data": f"del:{name}"}
        ])
    rows.append([{"text": "🏠 Меню", "callback_data": "menu"}])
    send_screen_text(
        token,
        chat_id,
        "➖ <b>Выбери продавца, которого убрать:</b>",
        {"inline_keyboard": rows},
    )


def download_image(item):
    image_url = item.get("image")
    if not image_url:
        return None

    try:
        response = requests.get(
            image_url,
            headers=HEADERS,
            timeout=TIMEOUT,
        )
        response.raise_for_status()

        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith("image/"):
            print("Not an image:", item.get("id"), content_type)
            return None

        data = response.content
        if not data:
            return None

        extension = "jpg"
        if "png" in content_type:
            extension = "png"
        elif "webp" in content_type:
            extension = "webp"
        elif "jpeg" in content_type:
            extension = "jpg"

        return {
            "bytes": data,
            "filename": f"embleem_{item.get('id', 'image')}.{extension}",
            "content_type": content_type,
        }
    except Exception as exc:
        print("Image download failed:", item.get("id"), exc)
        return None


def send_item_card(token, chat_id, item, index, total):
    if not item.get("sale_type") or (
        item.get("sale_type") == "Аукцион" and not item.get("ends_at")
    ):
        item = enrich_item_sale_type(item)

    caption = (
        f"🏷 <b>{esc(item['title'])}</b>\n"
        f"👤 Продавец: <b>{esc(item['seller'])}</b>\n"
        f"💶 Цена: <b>{esc(item['price'])}</b>\n"
        f"🔨 Тип: <b>{esc(item.get('sale_type', 'Не удалось определить'))}</b>\n"
        f"📦 Лот: <code>{esc(item['id'])}</code>\n\n"
        f"Карточка {index + 1} из {total}"
    )

    keyboard = {"inline_keyboard": []}
    if item.get("url"):
        keyboard["inline_keyboard"].append([
            {"text": "🔗 Открыть на Osta.ee", "url": item["url"]}
        ])

    nav = []
    if index > 0:
        nav.append({"text": "⬅️ Предыдущая", "callback_data": f"item:{index - 1}"})
    if index + 1 < total:
        nav.append({"text": "Следующая ➡️", "callback_data": f"item:{index + 1}"})
    if nav:
        keyboard["inline_keyboard"].append(nav)

    keyboard["inline_keyboard"].append([
        {"text": "📋 К списку", "callback_data": "list:0"},
        {"text": "🏠 Меню", "callback_data": "menu"},
    ])

    markup = json.dumps(keyboard, ensure_ascii=False)

    image = download_image(item)
    if image:
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={
                    "chat_id": chat_id,
                    "caption": caption,
                    "parse_mode": "HTML",
                    "reply_markup": markup,
                },
                files={
                    "photo": (
                        image["filename"],
                        BytesIO(image["bytes"]),
                        image["content_type"],
                    )
                },
                timeout=TIMEOUT,
            )
            if response.ok:
                result = response.json()
                if result.get("ok"):
                    remember_screen(result["result"]["message_id"], chat_id)
                    return
            print("Telegram upload failed:", response.text)
        except Exception as exc:
            print("Telegram upload exception:", exc)

    # Telegram can fetch Osta.ee's own page preview (including og:image)
    # even when the image URL itself is not exposed by the Reader.
    clear_screen(token, chat_id)
    preview_text = caption + f"\n\n{item['url']}"
    data = {
        "chat_id": chat_id,
        "text": preview_text,
        "parse_mode": "HTML",
        "link_preview_options": json.dumps({"is_disabled": False}, ensure_ascii=False),
        "reply_markup": json.dumps(keyboard, ensure_ascii=False),
    }
    result = telegram_api(token, "sendMessage", data)
    remember_screen(result["result"]["message_id"], chat_id)


def send_full_list(token, chat_id, items, page=0):
    if not items:
        send_screen_text(
            token,
            chat_id,
            "🔎 Сейчас подходящих объявлений не найдено.",
            {"inline_keyboard": [[
                {"text": "🔄 Обновить", "callback_data": "refresh"},
                {"text": "🏠 Меню", "callback_data": "menu"},
            ]]},
        )
        return

    ordered = sorted(
        items.values(),
        key=lambda x: (x.get("seller", "").lower(), x.get("title", "").lower()),
    )

    per_page = 10
    total_pages = (len(ordered) + per_page - 1) // per_page
    page = max(0, min(page, total_pages - 1))
    start_i = page * per_page
    page_items = ordered[start_i:start_i + per_page]

    for item in page_items:
        enrich_item_sale_type(item)

    lines = [
        f"📋 <b>Эмблемы: {len(ordered)}</b>",
        f"Страница {page + 1} из {total_pages}",
        "",
    ]
    keyboard = {"inline_keyboard": []}

    for offset, item in enumerate(page_items, start=1):
        idx = start_i + offset - 1
        sale_type = item.get("sale_type", "Не удалось определить")
        if sale_type == "Аукцион":
            type_icon = "🔨"
        elif sale_type == "Без аукциона":
            type_icon = "💰"
        else:
            type_icon = "❔"

        lines.append(
            f"<b>{idx + 1}.</b> {esc(item.get('title', 'Без названия'))}\n"
            f"   👤 {esc(item.get('seller', 'Osta.ee'))}  "
            f"💶 {esc(item.get('price', 'Не указана'))}  "
            f"{type_icon} {esc(sale_type)}"
        )

        keyboard["inline_keyboard"].append([
            {
                "text": f"📷 Открыть #{idx + 1}",
                "callback_data": f"item:{idx}",
            }
        ])

    nav = []
    if page > 0:
        nav.append({"text": "⬅️ Назад", "callback_data": f"listpage:{page - 1}"})
    if page + 1 < total_pages:
        nav.append({"text": "Вперёд ➡️", "callback_data": f"listpage:{page + 1}"})
    if nav:
        keyboard["inline_keyboard"].append(nav)

    keyboard["inline_keyboard"].append([
        {"text": "🔄 Обновить", "callback_data": "refresh"},
        {"text": "🏠 Меню", "callback_data": "menu"},
    ])

    send_screen_text(
        token,
        chat_id,
        "\n".join(lines),
        keyboard,
    )

def answer_callback(token, callback_id):
    try:
        telegram_api(
            token,
            "answerCallbackQuery",
            {"callback_query_id": callback_id},
        )
    except Exception:
        pass


def add_seller_and_sync(sellers, username):
    sellers[username] = seller_url(username)
    save_sellers(sellers)

    try:
        seller_items = fetch_seller(username, sellers[username])
        current = load_items()
        current.update(seller_items)
        save_items(current)

        # Existing listings are not treated as newly added items.
        seen = load_seen()
        seen.update(seller_items.keys())
        save_seen(seen)

        return len(seller_items), None
    except Exception as exc:
        print(f"{username}: ERROR {exc}")
        return 0, str(exc)


def load_reminders():
    state = load_state()
    reminders = state.get("reminders", {})
    return reminders if isinstance(reminders, dict) else {}


def save_reminders(reminders):
    state = load_state()
    state["reminders"] = reminders
    save_state(state)


def add_reminder(item_id, ends_at):
    if not ends_at:
        return False, "У этого лота не найдено время окончания."

    now = int(time.time())
    remind_at = int(ends_at) - 30 * 60

    if remind_at <= now:
        return False, "До конца лота меньше 30 минут."

    reminders = load_reminders()
    reminders[str(item_id)] = {
        "item_id": str(item_id),
        "ends_at": int(ends_at),
        "remind_at": remind_at,
        "sent": False,
    }
    save_reminders(reminders)
    return True, None


def remove_reminder(item_id):
    reminders = load_reminders()
    reminders.pop(str(item_id), None)
    save_reminders(reminders)


def process_reminders(token, chat_id):
    reminders = load_reminders()
    if not reminders:
        return

    now = int(time.time())
    changed = False

    items = load_items()

    for item_id, reminder in list(reminders.items()):
        if reminder.get("sent"):
            continue

        if now < int(reminder.get("remind_at", 0)):
            continue

        item = items.get(item_id)
        if not item:
            reminder["sent"] = True
            changed = True
            continue

        title = item.get("title", "Эмблема")
        url = item.get("url", "")

        telegram_api(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": (
                    "⏰ <b>Напоминание!</b>\n\n"
                    f"🏷 <b>{esc(title)}</b>\n"
                    "🔨 До конца лота осталось около 30 минут.\n\n"
                    f'<a href="{url}">Открыть лот на Osta.ee</a>'
                ),
                "parse_mode": "HTML",
            },
        )

        reminder["sent"] = True
        changed = True

    if changed:
        save_reminders(reminders)


def process_updates(token, chat_id, items, sellers, poll_timeout=1):
    offset = load_offset()
    state = load_state()
    response = telegram_api(
        token,
        "getUpdates",
        {
            "offset": offset + 1,
            "timeout": poll_timeout,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        },
    )
    updates = response.get("result", [])

    for update in updates:
        update_id = update["update_id"]
        save_offset(update_id)

        message = update.get("message")
        if message:
            incoming_chat = str(message.get("chat", {}).get("id", ""))
            if incoming_chat != str(chat_id):
                continue

            text_raw = (message.get("text") or "").strip()
            text = text_raw.lower()

            if state.get("mode") == "add_seller":
                username = normalize_username(text_raw)
                if username:
                    count, error = add_seller_and_sync(sellers, username)
                    state = {}
                    save_state(state)

                    if error:
                        text_reply = (
                            f"✅ Продавец <code>{esc(username)}</code> добавлен.\n\n"
                            "⚠️ Не удалось сразу проверить его страницу. "
                            "Бот попробует снова автоматически."
                        )
                    else:
                        text_reply = (
                            f"✅ Продавец <code>{esc(username)}</code> добавлен.\n\n"
                            f"🔎 Найдено подходящих эмблем: <b>{count}</b>"
                        )

                    telegram_api(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": text_reply,
                            "parse_mode": "HTML",
                            "reply_markup": json.dumps(
                                main_keyboard(), ensure_ascii=False
                            ),
                        },
                    )
                else:
                    send_add_prompt(token, chat_id)
                continue

            if text in {"/start", "/menu", "меню"}:
                send_main_menu(token, chat_id)
            elif text in {"/list", "список"}:
                send_full_list(token, chat_id, items)
            elif text.startswith("/add "):
                username = normalize_username(text_raw[5:])
                if username:
                    count, error = add_seller_and_sync(sellers, username)

                    if error:
                        text_reply = (
                            f"✅ Продавец <code>{esc(username)}</code> добавлен.\n\n"
                            "⚠️ Не удалось сразу проверить его страницу. "
                            "Бот попробует снова автоматически."
                        )
                    else:
                        text_reply = (
                            f"✅ Продавец <code>{esc(username)}</code> добавлен.\n\n"
                            f"🔎 Найдено подходящих эмблем: <b>{count}</b>"
                        )

                    telegram_api(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": text_reply,
                            "parse_mode": "HTML",
                            "reply_markup": json.dumps(
                                main_keyboard(), ensure_ascii=False
                            ),
                        },
                    )
                else:
                    send_add_prompt(token, chat_id)
            elif text in {"/add", "добавить"}:
                state = {"mode": "add_seller"}
                save_state(state)
                send_add_prompt(token, chat_id)
            elif text in {"/sellers", "продавцы"}:
                send_sellers(token, chat_id, sellers)

        callback = update.get("callback_query")
        if callback:
            incoming_chat = str(
                callback.get("message", {}).get("chat", {}).get("id", "")
            )
            answer_callback(token, callback["id"])
            if incoming_chat != str(chat_id):
                continue

            data = callback.get("data", "")

            if data == "list:0":
                send_full_list(token, chat_id, items)
            elif data == "site_search":
                try:
                    site_items, site_failures = fetch_site_searches()
                    if site_items:
                        send_full_list(token, chat_id, site_items)
                    elif site_failures:
                        telegram_api(
                            token,
                            "sendMessage",
                            {
                                "chat_id": chat_id,
                                "text": "⚠️ Не удалось выполнить поиск по всему Osta.ee. Попробуй ещё раз.",
                                "reply_markup": json.dumps(
                                    {"inline_keyboard": [[
                                        {"text": "🔄 Повторить", "callback_data": "site_search"},
                                        {"text": "🏠 Меню", "callback_data": "menu"},
                                    ]]},
                                    ensure_ascii=False,
                                ),
                            },
                        )
                    else:
                        telegram_api(
                            token,
                            "sendMessage",
                            {
                                "chat_id": chat_id,
                                "text": "🔎 По заданным условиям сейчас ничего не найдено.",
                                "reply_markup": json.dumps(
                                    {"inline_keyboard": [[
                                        {"text": "🔄 Повторить", "callback_data": "site_search"},
                                        {"text": "🏠 Меню", "callback_data": "menu"},
                                    ]]},
                                    ensure_ascii=False,
                                ),
                            },
                        )
                except Exception:
                    telegram_api(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": "⚠️ Поиск по всему Osta.ee временно недоступен. Попробуй позже.",
                            "reply_markup": json.dumps(
                                {"inline_keyboard": [[
                                    {"text": "🔄 Повторить", "callback_data": "site_search"},
                                    {"text": "🏠 Меню", "callback_data": "menu"},
                                ]]},
                                ensure_ascii=False,
                            ),
                        },
                    )
            elif data == "refresh":
                send_full_list(token, chat_id, items, 0)
            elif data.startswith("listpage:"):
                try:
                    send_full_list(token, chat_id, items, int(data.split(":", 1)[1]))
                except (ValueError, IndexError):
                    pass
            elif data == "menu":
                send_main_menu(token, chat_id)
            elif data == "sellers":
                send_sellers(token, chat_id, sellers)
            elif data == "add_seller":
                state = {"mode": "add_seller"}
                save_state(state)
                send_add_prompt(token, chat_id)
            elif data == "remove_seller":
                send_remove_prompt(token, chat_id, sellers)
            elif data.startswith("del:"):
                username = data.split(":", 1)[1]
                if username in sellers:
                    del sellers[username]
                    save_sellers(sellers)
                send_sellers(token, chat_id, sellers)
            elif data.startswith("item:"):
                try:
                    index = int(data.split(":", 1)[1])
                    ordered = sorted(
                        items.values(),
                        key=lambda x: (
                            x.get("seller", "").lower(),
                            x.get("title", "").lower(),
                        ),
                    )
                    if 0 <= index < len(ordered):
                        send_item_card(
                            token,
                            chat_id,
                            ordered[index],
                            index,
                            len(ordered),
                        )
                except (ValueError, IndexError):
                    pass


def send_new_item(token, chat_id, item):
    if not item.get("sale_type"):
        item = enrich_item_sale_type(item)

    sale_type = item.get("sale_type", "Не удалось определить")
    if sale_type not in {"Без аукциона", "Аукцион"}:
        print(
            "No text notification:",
            item.get("id"),
            item.get("title"),
            sale_type,
        )
        return False

    text = (
        "🔔 <b>Новая эмблема!</b>\n\n"
        f"👤 <b>Продавец:</b> {esc(item.get('seller', 'Osta.ee'))}\n"
        f"🏷 <b>Название:</b> {esc(item.get('title', 'Без названия'))}\n"
        f"💶 <b>Цена:</b> {esc(item.get('price', 'Не указана'))}\n"
        f"💰 <b>Продажа:</b> {esc(sale_type)}\n"
        f"📦 <b>Лот:</b> <code>{esc(item.get('id', ''))}</code>\n\n"
        f'🔗 <a href="{item["url"]}">Открыть объявление</a>'
    )

    keyboard = {
        "inline_keyboard": [
            [{"text": "🔗 Открыть на Osta.ee", "url": item["url"]}],
            [{"text": "🚀 Открыть каталог", "web_app": {"url": WEB_APP_URL}}],
        ]
    }

    result = telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
            "reply_markup": json.dumps(keyboard, ensure_ascii=False),
        },
    )
    return bool(result.get("ok"))


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        sys.exit("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    sellers = load_sellers()
    seen = load_seen()
    all_items = {}
    failures = []

    for seller, url in sellers.items():
        try:
            seller_items = fetch_seller(seller, url)
            all_items.update(seller_items)
            print(f"{seller}: {len(seller_items)} matching listings")
        except Exception as exc:
            failures.append(f"{seller}: {exc}")
            print(f"{seller}: ERROR {exc}")


    cached_items = load_items()

    if all_items:
        save_items(all_items)
    elif cached_items:
        all_items = cached_items

    if not all_items:
        if failures:
            raise RuntimeError(
                "All Osta.ee checks failed: " + "; ".join(failures)
            )
        print("No matching listings found.")
        process_updates(token, chat_id, {}, sellers)
        return

    new_items = [
        item for item_id, item in all_items.items()
        if item_id not in seen
    ]

    for item in new_items:
        send_new_item(token, chat_id, item)
        seen.add(item["id"])

    seen.update(all_items.keys())
    save_seen(seen)

    process_reminders(token, chat_id)
    process_updates(token, chat_id, all_items, sellers)

    if failures:
        print("Some seller pages failed: " + "; ".join(failures))

    print(
        f"Tracked sellers: {len(sellers)}; "
        f"Found {len(all_items)} matching listings; "
        f"new: {len(new_items)}"
    )


if __name__ == "__main__":
    main()
