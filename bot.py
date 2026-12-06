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
ITEMS_FILE = Path("items.json")
UPDATE_FILE = Path("update_offset.txt")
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


def load_offset():
    if not UPDATE_FILE.exists():
        return 0
    try:
        return int(UPDATE_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def save_offset(offset):
    UPDATE_FILE.write_text(str(offset), encoding="utf-8")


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

        if KEYWORD not in title.lower():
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


def send_main_menu(token, chat_id):
    text = (
        "🤖 <b>Osta Embleem Bot</b>\n\n"
        "Следить за новыми эмблемами можно автоматически.\n"
        "Ниже — список всех найденных сейчас объявлений."
    )
    keyboard = {
        "inline_keyboard": [
            [{"text": "📋 Список эмблем", "callback_data": "list:0"}],
            [{"text": "🔄 Обновить список", "callback_data": "refresh"}],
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


def send_item_card(token, chat_id, item, index, total):
    caption = (
        f"🏷 <b>{esc(item['title'])}</b>\n"
        f"👤 Продавец: <b>{esc(item['seller'])}</b>\n"
        f"💶 Цена: <b>{esc(item['price'])}</b>\n"
        f"📦 Лот: <code>{esc(item['id'])}</code>\n\n"
        f"Карточка {index + 1} из {total}"
    )

    nav = []
    if index > 0:
        nav.append({"text": "⬅️ Предыдущая", "callback_data": f"item:{index - 1}"})
    if index + 1 < total:
        nav.append({"text": "Следующая ➡️", "callback_data": f"item:{index + 1}"})

    keyboard = {"inline_keyboard": []}
    if item.get("url"):
        keyboard["inline_keyboard"].append([
            {"text": "🔗 Открыть на Osta.ee", "url": item["url"]}
        ])
    if nav:
        keyboard["inline_keyboard"].append(nav)
    keyboard["inline_keyboard"].append([
        {"text": "📋 К списку", "callback_data": "list:0"},
        {"text": "🔄 Обновить", "callback_data": "refresh"},
    ])

    if item.get("image"):
        result = telegram_api(
            token,
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": item["image"],
                "caption": caption,
                "parse_mode": "HTML",
                "reply_markup": json.dumps(keyboard, ensure_ascii=False),
            },
        )
        return result

    return telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(keyboard, ensure_ascii=False),
        },
    )


def send_full_list(token, chat_id, items):
    if not items:
        telegram_api(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": "🔎 Сейчас подходящих объявлений не найдено.",
                "reply_markup": json.dumps(
                    {"inline_keyboard": [[
                        {"text": "🔄 Обновить", "callback_data": "refresh"}
                    ]]},
                    ensure_ascii=False,
                ),
            },
        )
        return

    ordered = sorted(
        items.values(),
        key=lambda x: (x.get("seller", "").lower(), x.get("title", "").lower()),
    )

    telegram_api(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": f"📋 <b>Все эмблемы сейчас: {len(ordered)}</b>",
            "parse_mode": "HTML",
            "reply_markup": json.dumps(
                {"inline_keyboard": [[
                    {"text": "🔄 Обновить", "callback_data": "refresh"}
                ]]},
                ensure_ascii=False,
            ),
        },
    )

    # Send cards one by one so every emblem has its own photo and controls.
    for index, item in enumerate(ordered):
        send_item_card(token, chat_id, item, index, len(ordered))


def answer_callback(token, callback_id):
    try:
        telegram_api(
            token,
            "answerCallbackQuery",
            {"callback_query_id": callback_id},
        )
    except Exception:
        pass


def process_updates(token, chat_id, items):
    offset = load_offset()
    response = telegram_api(
        token,
        "getUpdates",
        {
            "offset": offset + 1,
            "timeout": 1,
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

            text = (message.get("text") or "").strip().lower()
            if text in {"/start", "/menu", "меню"}:
                send_main_menu(token, chat_id)
            elif text in {"/list", "список"}:
                send_full_list(token, chat_id, items)

        callback = update.get("callback_query")
        if callback:
            incoming_chat = str(
                callback.get("message", {}).get("chat", {}).get("id", "")
            )
            if incoming_chat != str(chat_id):
                answer_callback(token, callback["id"])
                continue

            data = callback.get("data", "")
            answer_callback(token, callback["id"])

            if data == "list:0":
                send_full_list(token, chat_id, items)
            elif data == "refresh":
                send_full_list(token, chat_id, items)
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
    caption = (
        "🔔 <b>Новая эмблема на Osta.ee</b>\n\n"
        f"🏷 <b>{esc(item['title'])}</b>\n"
        f"👤 Продавец: <b>{esc(item['seller'])}</b>\n"
        f"💶 Цена: <b>{esc(item['price'])}</b>\n"
        f'🔗 <a href="{item["url"]}">Открыть объявление</a>'
    )

    keyboard = {
        "inline_keyboard": [
            [{"text": "🔗 Открыть на Osta.ee", "url": item["url"]}],
            [{"text": "📋 Список эмблем", "callback_data": "list:0"}],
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

    seen = load_seen()
    all_items = {}
    failures = []

    for seller, url in SELLERS.items():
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
        process_updates(token, chat_id, {})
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

    # Handle /start, /list and button presses on every run.
    process_updates(token, chat_id, all_items)

    if failures:
        print("Some seller pages failed: " + "; ".join(failures))

    print(
        f"Found {len(all_items)} matching listings; "
        f"new: {len(new_items)}"
    )


if __name__ == "__main__":
    main()
