"""Сверка последней записи цен (журнал base_price_apply_*.json) с текущими данными Ozon. Только чтение."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .base_price_apply import _differs, read_cards

FIELDS = ("price", "old_price", "min_price")


def latest_journal(root="."):
    files = []
    for sub in ("logs", "app/logs"):
        files += Path(root, sub).glob("base_price_apply_*.json")
    return max(files, key=lambda p: p.name) if files else None


def compare(payload, cards):
    bad = []
    for item in payload:
        offer = item["offer_id"]
        want = {k: float(item[k]) for k in FIELDS}
        card = cards.get(offer)
        if card is None:
            bad.append((offer, "нет в Ozon"))
        elif _differs(card, want):
            now = {k: card.get(k) or 0.0 for k in FIELDS}
            bad.append((offer, f"записано {want}, сейчас {now}"))
    return bad


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="Путь к журналу; по умолчанию последний в logs")
    args = parser.parse_args(argv)
    path = Path(args.file) if args.file else latest_journal()
    if not path or not path.exists():
        print("Журнал записи не найден")
        return 2
    payload = json.loads(path.read_text(encoding="utf-8"))["payload"]
    from .ozon_client import OzonClient
    cards = read_cards(OzonClient(), [i["offer_id"] for i in payload])
    bad = compare(payload, cards)
    print(f"Журнал: {path.name}; SKU в записи: {len(payload)}; отличаются сейчас: {len(bad)}")
    for offer, text in bad[:20]:
        print(f"  {offer}: {text}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
