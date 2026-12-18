"""Proxy list parsing, plus catalog matching when DATABASE_URL is set."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from spelltag_proxies import (  # noqa: E402
    _fold_norm,
    _local_rank,
    match_proxy_text,
    parse_proxy_list,
)

SAMPLE = """
Pokemon - 4
1 Ludicolo PL 34
1 Charizard PR-SW SWSH066
1 Ditto ◇ LOT 154
1 Field Blower GRI 125a
1 Flaaffy SIT TG03
1 Pikachu CEC 241

Trainer - 1
1 Aaron's Collection RR 88
1 Not A Real Card ZZ 99999
2 Ludicolo (PL 34)
"""


def test_parse_skips_headers_and_reads_both_shapes() -> None:
    entries, bad = parse_proxy_list(SAMPLE)
    assert bad == []
    assert [e["name"] for e in entries] == [
        "Ludicolo",
        "Charizard",
        "Ditto ◇",
        "Field Blower",
        "Flaaffy",
        "Pikachu",
        "Aaron's Collection",
        "Not A Real Card",
        "Ludicolo",
    ]
    assert entries[1]["set_code"] == "PR-SW" and entries[1]["number"] == "SWSH066"
    assert entries[2]["set_code"] == "LOT"
    assert entries[-1]["quantity"] == 2
    assert entries[-1]["set_code"] == "PL"


def test_unreadable_digit_line_is_reported() -> None:
    entries, bad = parse_proxy_list("1 Onlyname\nPokemon - 3\n")
    assert entries == []
    assert bad[0]["reason"] == "unreadable"


def test_fold_and_rank() -> None:
    assert _fold_norm("Togetic δ") == _fold_norm("Togetic")
    assert _fold_norm("Ditto ◇") == "ditto"
    assert _local_rank("34", "34") == 0
    assert _local_rank("034", "34") == 1
    assert _local_rank("125", "125a") == 3
    assert _local_rank("SWSH066", "SWSH066") == 0


def test_db_sample_list() -> None:
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as conn:
            result = match_proxy_text(conn, SAMPLE)
    finally:
        engine.dispose()
    by_line = {row["raw"]: row for row in result["items"]}
    assert by_line["1 Ludicolo PL 34"]["card_id"] == "pl1-34"
    assert by_line["1 Charizard PR-SW SWSH066"]["card_id"] == "swshp-SWSH066"
    assert by_line["1 Ditto ◇ LOT 154"]["card_id"] == "sm8-154"
    assert by_line["1 Field Blower GRI 125a"]["card_id"] == "sm2-125"
    assert by_line["1 Flaaffy SIT TG03"]["card_id"] == "swsh12.5tg-TG03"
    assert by_line["1 Pikachu CEC 241"]["card_id"] == "sm12-241"
    assert by_line["1 Aaron's Collection RR 88"]["card_id"] == "pl2-88"
    assert by_line["1 Not A Real Card ZZ 99999"]["status"] == "unmatched"
    assert by_line["2 Ludicolo (PL 34)"]["card_id"] == "pl1-34"
    assert by_line["2 Ludicolo (PL 34)"]["quantity"] == 2
    assert result["copies"] == 9
    assert result["pages"] == 1


def test_db_rejects_huge_quantity() -> None:
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as conn:
            try:
                match_proxy_text(conn, "61 Ludicolo PL 34\n")
            except HTTPException as exc:
                assert exc.status_code == 400
                return
    finally:
        engine.dispose()
    raise AssertionError("expected HTTP 400")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        if fn.__name__.startswith("test_db_") and not os.environ.get("DATABASE_URL"):
            print(f"skip {fn.__name__} (no DATABASE_URL)")
            continue
        fn()
        print("ok", fn.__name__)
    print("ok")
