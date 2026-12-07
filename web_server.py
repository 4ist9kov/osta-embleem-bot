import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bot import (
    fetch_seller,
    enrich_item_sale_type,
    load_items,
    load_sellers,
    save_sellers,
    seller_url,
    save_items,
    load_seen,
    save_seen,
    load_reminders,
    add_reminder,
    remove_reminder,
    download_image,
)

WEB_DIR = Path(__file__).parent / "webapp"
MAX_AGE = 86400


def validate_init_data(raw):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    expected_user_id = str(os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    if not token or not raw:
        return None

    try:
        params = dict(parse_qs(raw, keep_blank_values=True))
        received_hash = params.pop("hash", [None])[0]
        if not received_hash:
            return None

        check_string = "\n".join(
            f"{key}={params[key][0]}"
            for key in sorted(params)
        )
        secret_key = hmac.new(
            b"WebAppData",
            token.encode(),
            hashlib.sha256,
        ).digest()
        calculated = hmac.new(
            secret_key,
            check_string.encode(),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(calculated, received_hash):
            return None

        auth_date = int(params.get("auth_date", ["0"])[0])
        if time.time() - auth_date > MAX_AGE:
            return None

        user = json.loads(params.get("user", ["{}"])[0])
        user_id = str(user.get("id", ""))
        if expected_user_id and user_id != expected_user_id:
            return None
        return user
    except Exception:
        return None


def normalize_seller(value):
    value = (value or "").strip().lstrip("@")
    if not value or len(value) > 80:
        raise ValueError("Неверный username продавца")
    return value


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_file(self, rel_path):
        target = (WEB_DIR / rel_path).resolve()
        root = WEB_DIR.resolve()
        if root not in target.parents and target != root:
            self.send_error(404)
            return
        if not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        content_type = "text/plain; charset=utf-8"
        if target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def auth(self):
        user = validate_init_data(self.headers.get("X-Telegram-Init-Data", ""))
        if not user:
            self.send_json({"error": "Telegram authorization failed"}, 401)
            return None
        return user

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/catalog":
            if not self.auth():
                return

            items = list(load_items().values())
            sellers = load_sellers()

            # All listing metadata is already parsed from the seller/search
            # page. Opening the Mini App must not trigger one Jina request per item.
            changed = False
            for item in items:
                if not item.get("sale_type") or (
                    item.get("sale_type") == "Аукцион"
                    and not item.get("ends_at")
                ):
                    try:
                        enrich_item_sale_type(item)
                        changed = True
                    except Exception:
                        pass

                item["image_proxy"] = (
                    "/api/image?id="
                    + item.get("id", "")
                    + "&v="
                    + str(item.get("id", ""))
                )

            if changed:
                save_items({item["id"]: item for item in items})

            self.send_json({
                "items": items,
                "sellers": sorted(sellers.keys(), key=str.lower),
                "updated_at": int(time.time()),
                "reminders": sorted(load_reminders().keys()),
            })
            return

        if parsed.path == "/api/image":
            item_id = parse_qs(parsed.query).get("id", [""])[0]
            item = load_items().get(item_id)
            if not item or not item.get("image"):
                self.send_error(404)
                return

            try:
                image = download_image(item)
                if not image:
                    self.send_error(404)
                    return

                self.send_response(200)
                self.send_header("Content-Type", image["content_type"])
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("Content-Length", str(len(image["bytes"])))
                self.end_headers()
                self.wfile.write(image["bytes"])
            except Exception:
                self.send_error(404)
            return

        self.serve_file(parsed.path.lstrip("/") or "index.html")

    def do_POST(self):
        if not self.auth():
            return

        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_json({"error": "Неверный JSON"}, 400)
            return

        sellers = load_sellers()

        try:
            if parsed.path == "/api/reminder":
                item_id = str(payload.get("item_id", "")).strip()
                enabled = bool(payload.get("enabled", True))
                item = load_items().get(item_id)
                if not item:
                    self.send_json({"error": "Лот не найден"}, 404)
                    return

                if enabled:
                    ok, error = add_reminder(
                        item_id,
                        item.get("ends_at"),
                    )
                    if not ok:
                        self.send_json({"error": error}, 400)
                        return
                else:
                    remove_reminder(item_id)

                self.send_json({
                    "ok": True,
                    "enabled": enabled,
                    "reminders": sorted(load_reminders().keys()),
                })
                return

            if parsed.path == "/api/sellers/add":
                seller = normalize_seller(payload.get("seller"))
                url = seller_url(seller)

                seller_items = fetch_seller(seller, url)

                sellers[seller] = url
                save_sellers(sellers)

                items = load_items()
                items.update(seller_items)
                save_items(items)

                # Existing listings from a newly added seller are baseline,
                # not new alerts.
                seen = load_seen()
                seen.update(seller_items.keys())
                save_seen(seen)

                self.send_json({
                    "ok": True,
                    "sellers": sorted(sellers),
                    "found": len(seller_items),
                })
                return

            if parsed.path == "/api/sellers/remove":
                seller = normalize_seller(payload.get("seller"))
                if seller not in sellers:
                    self.send_json({"error": "Продавец не найден"}, 404)
                    return
                if len(sellers) <= 1:
                    self.send_json({"error": "Нельзя удалить последнего продавца"}, 400)
                    return
                del sellers[seller]
                save_sellers(sellers)
                self.send_json({"ok": True, "sellers": sorted(sellers)})
                return

            self.send_json({"error": "Не найдено"}, 404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, 400)


def start_web_server():
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Mini App server listening on :{port}")
    server.serve_forever()
