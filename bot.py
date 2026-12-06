import json
import os
import re
import sys
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

DEFAULT_SELLERS = {
    "erika2904": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=erika2904",
    "poiss123": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=poiss123",
    "Roobik": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Roobik",
    "Teadjamees": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Teadjamees",
    "Moment7": "https://www.osta.ee/?fuseaction=listing.seller&q%5Bseller%5D=Moment7",
}

KEYWORD = "embleem"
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
ID_RE = re.compile(r"(\d{6,})")
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://(?:www\.)?osta\.ee/[^)]+?-?(\d{6,})\.html[^)]*)\)")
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


def fetch_reader(url):
    reader_url = "https://r.jina.ai/" + url
    response = requests.get(reader_url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.text



def fetch_image_urls(url, title=""):
    try:
        # Free Jina Reader GET. Do not send X-Engine=browser here because
        # that variant requires authentication; the default Reader engine
        # already uses browser rendering.
        response = requests.get(
            "https://r.jina.ai/" + url,
            headers={
                **HEADERS,
                "Accept": "application/json",
                "X-Retain-Images": "all",
                "X-With-Images-Summary": "true",
                "X-With-Generated-Alt": "true",
                "X-No-Cache": "true",
            },
            timeout=TIMEOUT,
        )

        print("Jina image request:", response.status_code, url)
        response.raise_for_status()

        candidates = []

        try:
            payload = response.json()
            data = payload.get("data", payload)

            def collect(value):
                if isinstance(value, str):
                    if value.startswith(("http://", "https://")):
                        candidates.append(value)
                    return

                if isinstance(value, list):
                    for nested in value:
                        collect(nested)
                    return

                if isinstance(value, dict):
                    for key in (
                        "url",
                        "src",
                        "link",
                        "image_url",
                        "original_url",
                    ):
                        nested = value.get(key)
                        if isinstance(nested, str):
                            collect(nested)

                    for key in ("images", "image"):
                        nested = value.get(key)
                        if isinstance(nested, (dict, list, str)):
                            collect(nested)

            if isinstance(data, dict):
                collect(data.get("images", []))
                if not candidates:
                    collect(data.get("content", ""))
            else:
                collect(data)
        except ValueError:
            pass

        # Fallback to Markdown image syntax.
        markdown = response.text
        candidates.extend(
            image_url
            for _, image_url in re.findall(
                r"!\[([^\]]*)\]\((https?://[^)\s]+)\)",
                markdown,
            )
        )

        blocked = (
            "logo", "favicon", "avatar", "facebook", "twitter",
            "youtube", "banner", "sprite",
        )

        unique = []
        for image_url in candidates:
            image_url = urljoin(url, image_url).rstrip(".,)")
            if image_url in unique:
                continue
            if any(marker in image_url.lower() for marker in blocked):
                continue
            unique.append(image_url)

        print(
            "Jina images found:",
            url,
            len(unique),
            unique[:3],
        )
        return unique

    except Exception as exc:
        print(
            "Jina image extraction failed:",
            url,
            type(exc).__name__,
            exc,
        )
        return []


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

        lower_title = title.lower()
        if KEYWORD not in lower_title:
            continue
        if any(term in lower_title for term in EXCLUDED_TERMS):
            continue

        block = "\n".join(lines[i:i + 8])
        price = parse_price(block)

        image = None
        for candidate in lines[i:i + 8]:
            image_match = re.search(
                r"!\[[^\]]*\]\((https?://[^)]+)\)",
                candidate,
            )
            if image_match:
                image = image_match.group(1)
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
    lines = markdown.splitlines()
    result = {}
    for i, line in enumerate(lines):
        match = LINK_RE.search(line)
        if not match:
            continue
        title = re.sub(r"\s+", " ", match.group(1)).strip()
        url = match.group(2)
        item_id = match.group(3)
        lower = title.lower()

        # We are interested in Estonian military insignia rather than every
        # generic emblem on Osta.ee.
        has_embleem = "embleem" in lower
        has_military = any(word in lower for word in MILITARY_KEYWORDS)
        if not (has_embleem and has_military):
            continue
        if any(term in lower for term in EXCLUDED_TERMS):
            continue

        block = "\n".join(lines[i:i + 8])
        image = None
        for candidate in lines[i:i + 8]:
            image_match = re.search(
                r"!\[[^\]]*\]\((https?://[^)]+)\)",
                candidate,
            )
            if image_match:
                image = image_match.group(1)
                break

        result[item_id] = {
            "id": item_id,
            "title": title,
            "seller": extract_seller_from_block(block) or "Osta.ee",
            "price": parse_price(block),
            "url": url,
            "image": image,
            "source": "site",
        }
    return result


def extract_seller_from_block(block):
    match = re.search(
        r"(?:Müüja|Seller|Продавец)\s*[:|]\s*([A-Za-z0-9_.-]+)",
        block,
        re.I,
    )
    return match.group(1) if match else None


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
    text = re.sub(r"\s+", " ", (markdown or "")).lower()

    # Osta.ee auction: these are the strongest, page-level indicators.
    auction_controls = [
        "tee pakkumine oksjonil",
        "sinu pakkumine",
    ]
    auction_state = [
        "hetke hind",
        "pikenev lõpp",
        "viimati pakkus",
        "pakkumise samm",
    ]

    # A visible bidding control always wins, even when OstaKohe is also present.
    if any(signal in text for signal in auction_controls):
        return "Аукцион"

    # A page with several live-auction fields is also an auction.
    if text.count("hetke hind") and any(signal in text for signal in auction_state[1:]):
        return "Аукцион"

    # Fixed-price sale: OstaKohe / Osta kohe without auction controls.
    if "ostakohe" in text or "osta kohe" in text:
        return "Без аукциона"

    return "Не удалось определить"


def enrich_item_sale_type(item):
    try:
        markdown = fetch_reader(item["url"])
        item["sale_type"] = detect_sale_type(markdown)
    except Exception as exc:
        print("Sale type fetch failed:", item.get("id"), exc)
        item["sale_type"] = "Не удалось определить"
    return item


def fetch_seller(seller, url):
    markdown = fetch_reader(url)
    items = parse_reader(markdown, seller)

    if not items:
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


def fetch_main_image(url, title=""):
    # First ask Jina for the image list belonging to THIS listing page.
    # This avoids using images extracted from the seller/search listing page.
    try:
        image_urls = fetch_image_urls(url, title=title)
        if image_urls:
            print("Jina main image:", url, image_urls[0])
            return image_urls[0]
    except Exception as exc:
        print("Jina per-item image lookup failed:", url, exc)

    # Fallback: inspect the actual Osta HTML for og:image / JSON-LD.
    try:
        response = requests.get(
            url,
            headers={
                **HEADERS,
                "Accept": "text/html,application/xhtml+xml",
            },
            timeout=TIMEOUT,
            allow_redirects=True,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        candidates = []

        for meta in soup.find_all("meta"):
            prop = (
                meta.get("property")
                or meta.get("name")
                or meta.get("itemprop")
                or ""
            ).lower()
            content = (meta.get("content") or "").strip()
            if content and prop in {
                "og:image",
                "twitter:image",
                "twitter:image:src",
                "image",
            }:
                candidates.append(content)

        for script in soup.find_all("script", type="application/ld+json"):
            try:
                payload = json.loads(script.string or script.get_text() or "")
            except Exception:
                continue

            def collect(value):
                found = []
                if isinstance(value, dict):
                    image = value.get("image")
                    if isinstance(image, str):
                        found.append(image)
                    elif isinstance(image, list):
                        found.extend(x for x in image if isinstance(x, str))
                    elif isinstance(image, dict):
                        image_url = image.get("url")
                        if isinstance(image_url, str):
                            found.append(image_url)
                    for nested in value.values():
                        found.extend(collect(nested))
                elif isinstance(value, list):
                    for nested in value:
                        found.extend(collect(nested))
                return found

            candidates.extend(collect(payload))

        blocked = (
            "logo", "favicon", "avatar", "facebook", "twitter",
            "youtube", "banner", "sprite",
        )

        seen = set()
        for image_url in candidates:
            image_url = urljoin(response.url, image_url)
            if image_url in seen:
                continue
            seen.add(image_url)
            if not any(x in image_url.lower() for x in blocked):
                print("OG/JSON-LD main image:", url, image_url)
                return image_url

    except Exception as exc:
        print("Direct Osta image lookup failed:", url, exc)

    return None


def enrich_item_image(item):
    try:
        item["image"] = fetch_main_image(
            item["url"],
            title=item.get("title", ""),
        )
        if item["image"]:
            print("Selected main image:", item.get("id"), item["image"])
        else:
            print("No main image found:", item.get("id"))
    except Exception as exc:
        print("Image lookup failed:", item.get("id"), exc)
        item["image"] = None
    return item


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
    item = enrich_item_image(item)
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
                    sellers[username] = seller_url(username)
                    save_sellers(sellers)
                    state = {}
                    save_state(state)
                    telegram_api(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": (
                                f"✅ Продавец <code>{esc(username)}</code> "
                                "добавлен.\n\n"
                                "Он будет проверяться при следующем запуске."
                            ),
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
                    sellers[username] = seller_url(username)
                    save_sellers(sellers)
                    telegram_api(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": f"✅ Продавец <code>{esc(username)}</code> добавлен.",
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
    item = enrich_item_sale_type(item)

    sale_type = item.get("sale_type", "Не удалось определить")
    if sale_type != "Без аукциона":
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
        f"💰 <b>Продажа:</b> Без аукциона\n"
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
