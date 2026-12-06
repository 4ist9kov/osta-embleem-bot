import os
import time
from datetime import datetime, timezone

from bot import (
    fetch_seller,
    load_items,
    load_seen,
    load_sellers,
    process_updates,
    save_items,
    save_seen,
    send_new_item,
    enrich_item_sale_type,
)

POLL_SECONDS = 60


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

    cached_items = load_items()
    if all_items:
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
    ]

    for item in new_items:
        try:
            item = enrich_item_sale_type(item)
            if item.get("sale_type") == "Без аукциона":
                send_new_item(token, chat_id, item)
            else:
                print("No notification for", item["id"], item.get("sale_type"))
            seen.add(item["id"])
            print("New item sent:", item["id"], item["title"])
        except Exception as exc:
            print("Telegram send error:", exc)

    seen.update(all_items.keys())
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

    last_check = 0

    print("Osta Embleem Bot started.")

    while True:
        now = time.time()

        if now - last_check >= POLL_SECONDS:
            check_sellers(token, chat_id)
            last_check = now

        sellers = load_sellers()
        items = load_items()

        try:
            # Long polling keeps Telegram controls responsive.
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
