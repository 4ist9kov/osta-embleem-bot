import json
import os
import re
import sys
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
    auction_signals = [
        "enampakkumine", "enampakkumisel", "pakkumise samm",
        "pakkumised", "hetke hind", "oksjon", "auction", "bidding",
    ]
    fixed_signals = [
        "osta kohe", "fikseeritud hind", "kohe ostmiseks",
        "osta nüüd", "buy now",
    ]
    auction_score = sum(1 for signal in auction_signals if signal in text)
    fixed_score = sum(1 for signal in fixed_signals if signal in text)
    if auction_score > 0 and auction_score >= fixed_score:
        return "Аукцион"
    if fixed_score > 0 and fixed_score > auction_score:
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


def main_keyboard():
    return {
        "inline_keyboard": [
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
    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(main_keyboard(), ensure_ascii=False),
        },
    )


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
    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(keyboard, ensure_ascii=False),
        },
    )


def send_add_prompt(token, chat_id):
    text = (
        "➕ <b>Добавление продавца</b>\n\n"
        "Напиши username продавца Osta.ee.\n"
        "Например:\n"
        "<code>newuser123</code>\n\n"
        "Можно также прислать ссылку на его страницу продавца."
    )
    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(
                {
                    "inline_keyboard": [[
                        {"text": "❌ Отмена", "callback_data": "menu"}
                    ]]
                },
                ensure_ascii=False,
            ),
        },
    )


def send_remove_prompt(token, chat_id, sellers):
    rows = []
    for name in sorted(sellers):
        rows.append([
            {"text": f"❌ {name}", "callback_data": f"del:{name}"}
        ])
    rows.append([{"text": "🏠 Меню", "callback_data": "menu"}])

    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": "➖ <b>Выбери продавца, которого убрать:</b>",
            "parse_mode": "HTML",
            "reply_markup": json.dumps(
                {"inline_keyboard": rows},
                ensure_ascii=False,
            ),
        },
    )



def enrich_item_image(item):
    if item.get("image"):
        return item

    try:
        markdown = fetch_reader(item["url"])
        candidates = re.findall(
            r"!\[[^\]]*\]\((https?://[^)]+)\)",
            markdown,
        )
        if candidates:
            item["image"] = candidates[0]
            return item

        candidates = re.findall(
            r"https?://[^\s)<>]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s)<>]*)?",
            markdown,
            re.I,
        )
        if candidates:
            item["image"] = candidates[0]
    except Exception as exc:
        print("Image fetch failed:", item.get("id"), exc)

    return item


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
        keyboard["inline_keyboard"].append([{
            "text": "🔗 Открыть на Osta.ee", "url": item["url"]
        }])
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
    if item.get("image"):
        try:
            resp = requests.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={"chat_id": chat_id, "photo": item["image"], "caption": caption, "parse_mode": "HTML", "reply_markup": markup},
                timeout=TIMEOUT,
            )
            if resp.ok:
                return
            print("sendPhoto failed:", resp.text)
        except Exception as exc:
            print("sendPhoto exception:", exc)
    telegram_api(token, "sendMessage", {
        "chat_id": chat_id,
        "text": caption + "\n\n📷 Фото недоступно прямо сейчас.",
        "parse_mode": "HTML",
        "reply_markup": markup,
    })

def send_full_list(token, chat_id, items, page=0):
    if not items:
        telegram_api(token, "sendMessage", {"chat_id": chat_id, "text": "🔎 Сейчас подходящих объявлений не найдено."})
        return
    ordered = sorted(items.values(), key=lambda x: (x.get("seller", "").lower(), x.get("title", "").lower()))
    per_page = 5
    total_pages = (len(ordered) + per_page - 1) // per_page
    page = max(0, min(page, total_pages - 1))
    start_i = page * per_page
    page_items = ordered[start_i:start_i + per_page]
    nav = []
    if page > 0:
        nav.append({"text": "⬅️ Назад", "callback_data": f"page:{page - 1}"})
    if page + 1 < total_pages:
        nav.append({"text": "Вперёд ➡️", "callback_data": f"page:{page + 1}"})
    keyboard = {"inline_keyboard": []}
    if nav:
        keyboard["inline_keyboard"].append(nav)
    keyboard["inline_keyboard"].append([{
        "text": "🔄 Обновить", "callback_data": "refresh"
    }, {"text": "🏠 Меню", "callback_data": "menu"}])
    telegram_api(token, "sendMessage", {
        "chat_id": chat_id,
        "text": f"📋 <b>Эмблемы: {len(ordered)}</b>\nСтраница {page + 1} из {total_pages}",
        "parse_mode": "HTML",
        "reply_markup": json.dumps(keyboard, ensure_ascii=False),
    })
    for offset, item in enumerate(page_items):
        send_item_card(token, chat_id, item, start_i + offset, len(ordered))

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
            elif data.startswith("page:"):
                try:
                    send_full_list(token, chat_id, items, int(data.split(":", 1)[1]))
                except (ValueError, IndexError):
                    pass
            elif data.startswith("page:"):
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
    item = enrich_item_image(item)
    item = enrich_item_sale_type(item)
    if item.get("sale_type") != "Без аукциона":
        print("Skipping notification:", item.get("id"), item.get("sale_type"))
        return
    caption = (
        "🔔 <b>Новая эмблема на Osta.ee</b>\n\n"
        f"🏷 <b>{esc(item['title'])}</b>\n"
        f"👤 Продавец: <b>{esc(item['seller'])}</b>\n"
        f"💶 Цена: <b>{esc(item['price'])}</b>\n"
        f"🔨 Тип: <b>{esc(item.get('sale_type', 'Не удалось определить'))}</b>\n"
        f'🔗 <a href="{item["url"]}">Открыть объявление</a>'
    )

    keyboard = {
        "inline_keyboard": [
            [{"text": "🔗 Открыть на Osta.ee", "url": item["url"]}],
            [{"text": "📋 Список эмблем", "callback_data": "list:0"}],
            [{"text": "🏠 Меню", "callback_data": "menu"}],
        ]
    }

    if item.get("image"):
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            data={
                "chat_id": chat_id,
                "photo": item["image"],
                "caption": caption,
                "parse_mode": "HTML",
                "reply_markup": json.dumps(keyboard, ensure_ascii=False),
            },
            timeout=TIMEOUT,
        )
        if response.ok:
            return

    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(keyboard, ensure_ascii=False),
        },
    )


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
