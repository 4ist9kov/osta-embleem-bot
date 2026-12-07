import json
import os
import threading
import time
from datetime import datetime, timezone

from bot import (
    fetch_supplemental_emblems,
    fetch_seller,
    load_items,
    load_seen,
    load_sellers,
    process_updates,
    save_items,
    save_seen,
    send_new_item,
    telegram_api,
    process_reminders,
)
from web_server import start_web_server

POLL_SECONDS = 60
SUPPLEMENTAL_INTERVAL = 300
supplemental_last_run = 0
WEB_APP_URL = os.environ.get(
    "WEB_APP_URL",
    "https://osta-embleem-monitor-4ist9kov.fly.dev/",
)


def set_menu_button(token):
    try:
        telegram_api(
            token,
            "setChatMenuButton",
            {
                "menu_button": json.dumps(
                    {
                        "type": "web_app",
                        "text": "Каталог",
                        "web_app": {"url": WEB_APP_URL},
                    },
                    ensure_ascii=False,
                )
            },
        )
        print("Telegram Mini App menu button configured.")
    except Exception as exc:
        print("Mini App menu button setup failed:", exc)


def check_sellers(token, chat_id):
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

    global supplemental_last_run
    now = time.time()

    if now - supplemental_last_run >= SUPPLEMENTAL_INTERVAL:
        try:
            supplemental = fetch_supplemental_emblems()
            tracked_names = {str(name).casefold(): name for name in sellers}
            added_supplemental = 0

            for item_id, item in supplemental.items():
                seller = str(item.get("seller", "")).casefold()
                if seller in tracked_names and item_id not in all_items:
                    item["seller"] = tracked_names[seller]
                    all_items[item_id] = item
                    added_supplemental += 1

            print(
                "supplemental: matched tracked sellers",
                added_supplemental,
            )
        except Exception as exc:
            print("Supplemental emblem discovery failed:", exc)

        supplemental_last_run = now

    cached_items = load_items()

    if all_items:
        # Keep already known metadata when a seller-page refresh temporarily
        # omits it. This prevents losing a good photo or sale classification.
        for item_id, item in all_items.items():
            previous = cached_items.get(item_id, {})
            if not item.get("image") and previous.get("image"):
                item["image"] = previous["image"]
            if (
                previous.get("sale_type")
                and previous.get("sale_type_version") == 2
                and not item.get("sale_type")
            ):
                item["sale_type"] = previous["sale_type"]
                item["sale_type_version"] = 2

        # Sale type and end time now come from the seller-page block.
        save_items(all_items)
    elif cached_items:
        all_items = cached_items

    if not all_items:
        if failures:
            print("No seller data available:", "; ".join(failures))
        return

    new_items = [
        item for item_id, item in all_items.items()
        if item_id not in seen
        and item.get("sale_type") in {"Без аукциона", "Аукцион"}
    ]

    for item in new_items:
        try:
            sent = send_new_item(token, chat_id, item)
            sale_type = item.get("sale_type")

            # Remember classified listings. Unknown types stay unseen and
            # will be retried on the next monitoring cycle.
            if sale_type in {"Без аукциона", "Аукцион"}:
                seen.add(item["id"])

            print(
                "New item processed:",
                item["id"],
                item["title"],
                "notification=" + str(bool(sent)),
                "type=" + str(sale_type),
            )
        except Exception as exc:
            print("Telegram send error:", exc)

    # Do not mark the entire current catalog as seen here.
    # Only listings that were successfully classified above are added to seen.
    save_seen(seen)

    if failures:
        print("Seller failures:", "; ".join(failures))

    print(
        f"{datetime.now(timezone.utc).isoformat()} | "
        f"sellers={len(sellers)} listings={len(all_items)} new={len(new_items)}"
    )


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    threading.Thread(target=start_web_server, daemon=True).start()
    set_menu_button(token)

    last_check = 0

    print("Osta Embleem Bot started.")

    while True:
        now = time.time()

        if now - last_check >= POLL_SECONDS:
            check_sellers(token, chat_id)
            process_reminders(token, chat_id)
            last_check = now

        sellers = load_sellers()
        items = load_items()

        try:
            process_updates(
                token,
                chat_id,
                items,
                sellers,
                poll_timeout=5,
            )
        except Exception as exc:
            print("Telegram polling error:", exc)
            time.sleep(2)


if __name__ == "__main__":
    main()
