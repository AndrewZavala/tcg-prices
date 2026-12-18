"""Match a pasted CubeKoga list and return card art for proxy sheets.

CubeKoga's copy button writes lines like `1 Ludicolo PL 34`
(quantity, name, PTCGO set code, collector number). Nine cards at
2.48in by 3.46in fill one US Letter page.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

from pokemon_api import _image_url
from spelltag_cube_import import _ACCENT_FROM, _ACCENT_TO, _local_id_variants

router = APIRouter(tags=["proxies"])

_engine: Engine | None = None

MAX_LINE_QTY = 60
MAX_TOTAL_COPIES = 2000

# PTCGO codes that are blank on the set row in our catalog.
_SET_CODE_ALIASES: dict[str, tuple[str, ...]] = {
    "PR-SW": ("swshp",),
    "SMA": ("sma",),
}

_LINE_PAREN_RE = re.compile(
    r"^\s*(\d+)\s+(.+?)\s+\(([A-Za-z][A-Za-z0-9-]*)\s+([A-Za-z0-9]+)\)\s*$"
)
_LINE_PLAIN_RE = re.compile(
    r"^\s*(\d+)\s+(.+?)\s+([A-Za-z][A-Za-z0-9-]*)\s+([A-Za-z0-9]+)\s*$"
)
_DIGIT_LINE_RE = re.compile(r"^\s*\d+\s+\S")
_SUFFIX_NUM_RE = re.compile(r"^(\d+)([A-Za-z])$")


class ProxyMatchBody(BaseModel):
    text: str = Field(max_length=200_000)


def init_spelltag_proxies(engine: Engine) -> None:
    global _engine
    _engine = engine


def _display_norm(name: str) -> str:
    s = unicodedata.normalize("NFKC", name or "")
    s = s.replace("’", "'").replace("‘", "'").replace("´", "'")
    s = re.sub(r"\s+", " ", s).strip().casefold()
    s = re.sub(r"\blv\.\s*x\b", "lv.x", s)
    return s


def _fold_norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", _display_norm(name))
    s = s.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", s)


def _number_variants(num: str) -> list[str]:
    variants = list(_local_id_variants(num))
    suffix = _SUFFIX_NUM_RE.fullmatch(num)
    if suffix:
        digits, letter = suffix.group(1), suffix.group(2)
        variants.extend(_local_id_variants(digits))
        n = str(int(digits))
        variants.extend(
            [
                f"{digits}{letter.lower()}",
                f"{digits}{letter.upper()}",
                f"{n}{letter.lower()}",
                f"{n}{letter.upper()}",
            ]
        )
    return list(dict.fromkeys(v for v in variants if v))


def _local_rank(local_id: str, num: str) -> int:
    if local_id.lower() == num.lower():
        return 0
    if num.isdigit() and local_id.isdigit() and int(local_id) == int(num):
        return 1
    suffix = _SUFFIX_NUM_RE.fullmatch(num)
    if suffix and local_id.isdigit() and int(local_id) == int(suffix.group(1)):
        return 3
    return 2


def parse_proxy_list(raw: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (entries, unreadable lines)."""
    entries: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    for line_no, line in enumerate((raw or "").splitlines(), start=1):
        text_line = line.strip()
        if not text_line:
            continue
        match = _LINE_PAREN_RE.match(text_line) or _LINE_PLAIN_RE.match(text_line)
        if not match:
            if _DIGIT_LINE_RE.match(text_line):
                bad.append({"line_no": line_no, "raw": text_line, "reason": "unreadable"})
            continue
        qty = int(match.group(1))
        if qty < 1:
            continue
        entries.append(
            {
                "line_no": line_no,
                "quantity": qty,
                "name": match.group(2).strip(),
                "set_code": match.group(3).upper(),
                "number": match.group(4),
                "raw": text_line,
            }
        )
    return entries, bad


def _card_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "card_id": row["id"],
        "name": row["name"],
        "set_id": row["set_id"],
        "set_name": row["set_name"],
        "local_id": row["local_id"],
        "image_url": _image_url(
            row.get("image_url"),
            card_id=row.get("id"),
            local_id=row.get("local_id"),
            image_local=bool(row.get("image_local")),
            size="high",
        ),
    }


def _prefer_set(hits: list[dict[str, Any]], number: str) -> list[dict[str, Any]]:
    num = number.upper()
    if num.startswith("TG"):
        gallery = [h for h in hits if "tg" in h["set_id"]]
        if len(gallery) == 1:
            return gallery
    if num.startswith("GG"):
        gallery = [h for h in hits if h["set_id"].endswith("gg")]
        if len(gallery) == 1:
            return gallery
    if num.startswith("SV"):
        vault = [h for h in hits if h["set_id"] in ("sma", "swsh45sv") or h["set_id"].endswith("sv")]
        if len(vault) == 1:
            return vault
    return hits


def _pick_number_hit(hits: list[dict[str, Any]], entry: dict[str, Any]) -> dict[str, Any] | None:
    if not hits:
        return None
    best = min(_local_rank(h["local_id"], entry["number"]) for h in hits)
    if best > 2:
        narrowed = [h for h in hits if _local_rank(h["local_id"], entry["number"]) == best]
        return narrowed[0] if len(narrowed) == 1 else None
    narrowed = [h for h in hits if _local_rank(h["local_id"], entry["number"]) == best]
    if len(narrowed) == 1:
        return narrowed[0]
    want = _display_norm(entry["name"])
    want_fold = _fold_norm(entry["name"])
    named = [h for h in narrowed if _display_norm(h["name"]) == want or _fold_norm(h["name"]) == want_fold]
    pool = named or narrowed
    pool = _prefer_set(pool, entry["number"])
    if len(pool) == 1:
        return pool[0]
    if named and len(named) == 1:
        return named[0]
    return None


def _load_set_ids(conn) -> dict[str, list[str]]:
    rows = conn.execute(
        text("SELECT id, upper(coalesce(tcg_online_code, '')) AS code FROM pokemon_sets")
    ).mappings().all()
    by_code: dict[str, list[str]] = {}
    known_ids = set()
    for row in rows:
        known_ids.add(row["id"])
        if row["code"]:
            by_code.setdefault(row["code"], []).append(row["id"])
    for code, extra in _SET_CODE_ALIASES.items():
        ids = by_code.setdefault(code, [])
        for set_id in extra:
            if set_id in known_ids and set_id not in ids:
                ids.append(set_id)
    return by_code


def _load_by_set_local(conn, set_ids: list[str], local_ids: list[str]) -> list[dict[str, Any]]:
    if not set_ids or not local_ids:
        return []
    rows = conn.execute(
        text(
            """
            SELECT c.id, c.name, c.set_id, c.local_id, c.image_url, c.image_local,
                   s.name AS set_name
            FROM pokemon_cards c
            INNER JOIN pokemon_sets s ON s.id = c.set_id
            WHERE c.set_id = ANY(:set_ids)
              AND c.local_id = ANY(:local_ids)
            """
        ),
        {"set_ids": set_ids, "local_ids": local_ids},
    ).mappings().all()
    return [dict(r) for r in rows]


def _unmatched_reason(entry: dict[str, Any], *, ambiguous: bool) -> str:
    if entry["set_code"] == "CKCC":
        if ambiguous:
            return "CKCC isn't a collector number, and several printings share that name"
        return "CKCC isn't a collector number, and that name isn't in the catalog"
    if ambiguous:
        return "several printings share that name"
    return "not in the catalog"


def _load_by_folded_names(conn, folds: list[str]) -> list[dict[str, Any]]:
    if not folds:
        return []
    rows = conn.execute(
        text(
            """
            SELECT c.id, c.name, c.set_id, c.local_id, c.image_url, c.image_local,
                   s.name AS set_name
            FROM pokemon_cards c
            INNER JOIN pokemon_sets s ON s.id = c.set_id
            WHERE lower(regexp_replace(
                    translate(c.name, :accent_from, :accent_to),
                    '[^a-zA-Z0-9]+', '', 'g'
                  )) = ANY(:folds)
            """
        ),
        {"folds": folds, "accent_from": _ACCENT_FROM, "accent_to": _ACCENT_TO},
    ).mappings().all()
    return [dict(r) for r in rows]


def match_proxy_entries(conn, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_code = _load_set_ids(conn)
    set_ids: list[str] = []
    local_ids: list[str] = []
    for entry in entries:
        entry["_sets"] = by_code.get(entry["set_code"], [])
        entry["_locals"] = _number_variants(entry["number"])
        set_ids.extend(entry["_sets"])
        local_ids.extend(entry["_locals"])

    found = _load_by_set_local(conn, list(dict.fromkeys(set_ids)), list(dict.fromkeys(local_ids)))
    by_set_local: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in found:
        by_set_local.setdefault((row["set_id"], row["local_id"]), []).append(row)

    pending_names: list[dict[str, Any]] = []
    resolved: dict[int, dict[str, Any] | None] = {}
    for entry in entries:
        locals_ = set(entry["_locals"])
        hits: list[dict[str, Any]] = []
        seen: set[str] = set()
        for set_id in entry["_sets"]:
            for local in locals_:
                for row in by_set_local.get((set_id, local), []):
                    if row["id"] not in seen:
                        seen.add(row["id"])
                        hits.append(row)
        picked = _pick_number_hit(hits, entry)
        if picked:
            resolved[entry["line_no"]] = picked
        else:
            resolved[entry["line_no"]] = None
            pending_names.append(entry)

    name_rows = _load_by_folded_names(
        conn, list(dict.fromkeys(_fold_norm(e["name"]) for e in pending_names if _fold_norm(e["name"])))
    )
    by_display: dict[str, list[dict[str, Any]]] = {}
    by_fold: dict[str, list[dict[str, Any]]] = {}
    for row in name_rows:
        by_display.setdefault(_display_norm(row["name"]), []).append(row)
        by_fold.setdefault(_fold_norm(row["name"]), []).append(row)

    out: list[dict[str, Any]] = []
    for entry in entries:
        base = {
            "line_no": entry["line_no"],
            "quantity": entry["quantity"],
            "raw": entry["raw"],
            "query_name": entry["name"],
            "set_code": entry["set_code"],
            "number": entry["number"],
        }
        picked = resolved[entry["line_no"]]
        if picked is None and entry in pending_names:
            display_hits = by_display.get(_display_norm(entry["name"]), [])
            fold_hits = by_fold.get(_fold_norm(entry["name"]), [])
            if len(display_hits) == 1:
                picked = display_hits[0]
            elif len(fold_hits) == 1:
                picked = fold_hits[0]
            elif display_hits or fold_hits:
                base["status"] = "unmatched"
                base["reason"] = _unmatched_reason(entry, ambiguous=True)
                out.append(base)
                continue
        if picked is None:
            base["status"] = "unmatched"
            base["reason"] = _unmatched_reason(entry, ambiguous=False)
            out.append(base)
            continue
        base["status"] = "matched"
        base.update(_card_payload(picked))
        out.append(base)
    return out


def match_proxy_text(conn, raw: str) -> dict[str, Any]:
    entries, bad = parse_proxy_list(raw)
    for entry in entries:
        if entry["quantity"] > MAX_LINE_QTY:
            raise HTTPException(
                status_code=400,
                detail=f"Line {entry['line_no']} asks for more than {MAX_LINE_QTY} copies",
            )
    total = sum(e["quantity"] for e in entries)
    if total > MAX_TOTAL_COPIES:
        raise HTTPException(
            status_code=400,
            detail=f"That list is {total} cards. Print up to {MAX_TOTAL_COPIES} at a time",
        )
    items = match_proxy_entries(conn, entries) if entries else []
    for row in bad:
        items.append(
            {
                "line_no": row["line_no"],
                "quantity": 0,
                "raw": row["raw"],
                "query_name": "",
                "set_code": "",
                "number": "",
                "status": "unmatched",
                "reason": "couldn't read this line",
            }
        )
    items.sort(key=lambda r: r["line_no"])
    matched = [r for r in items if r["status"] == "matched"]
    return {
        "items": items,
        "matched": len(matched),
        "unmatched": len(items) - len(matched),
        "copies": sum(r["quantity"] for r in matched),
        "pages": (sum(r["quantity"] for r in matched) + 8) // 9,
    }


@router.post("/api/proxies/match")
def match_proxies(body: ProxyMatchBody):
    assert _engine is not None
    with _engine.connect() as conn:
        return match_proxy_text(conn, body.text)
