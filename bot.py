import json
import os
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import requests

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
SALE_TYPE_VERSION = 2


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

