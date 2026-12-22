"""Accent-insensitive name search helpers."""

import unittest

from pokemon_api import (
    canonical_category,
    fold_accents,
    fold_query_key,
    _parse_search_query,
    _resolve_has_ability_kind,
    _sql_accent_fold,
)


class AccentFoldTests(unittest.TestCase):
    def test_pokemon_accent_folds(self):
        self.assertEqual(fold_accents("Pokémon").lower(), "pokemon")
        self.assertEqual(fold_accents("Pokemon").lower(), "pokemon")
        self.assertEqual(fold_accents("POKÉMON").lower(), "pokemon")

    def test_other_accented_names(self):
        self.assertEqual(fold_accents("Flabébé").lower(), "flabebe")
        self.assertEqual(fold_accents("Nidoran♀"), "Nidoran♀")

    def test_sql_helper_uses_translate(self):
        sql = _sql_accent_fold("c.name")
        self.assertIn("translate(lower(c.name)", sql)
        self.assertIn("é", sql)
        from pokemon_api import _ACCENT_FROM, _ACCENT_TO

        self.assertEqual(len(_ACCENT_FROM), len(_ACCENT_TO))
        expected = {
            **{ch: "a" for ch in "àáâãäåāăą"},
            **{ch: "e" for ch in "èéêëēĕėęě"},
            **{ch: "i" for ch in "ìíîïīĭįı"},
            **{ch: "o" for ch in "òóôõöøōŏő"},
            **{ch: "u" for ch in "ùúûüūŭůűų"},
            **{ch: "y" for ch in "ýÿ"},
            "ñ": "n",
            "ç": "c",
        }
        self.assertEqual(dict(zip(_ACCENT_FROM, _ACCENT_TO)), expected)

    def test_query_tokens_treat_pokemon_spellings_the_same(self):
        self.assertEqual(fold_query_key("Pokémon"), "pokemon")
        self.assertEqual(fold_query_key("pokémon"), "pokemon")
        self.assertEqual(canonical_category("Pokémon"), "Pokemon")
        self.assertEqual(canonical_category("pokémon"), "Pokemon")
        for query in ("t:pokemon", "t:Pokémon", "t:pokémon"):
            self.assertEqual(_parse_search_query(query)["category"], "Pokemon")
        for query in ("has:poke-power", "has:poké-power", "has:Poké-Power"):
            self.assertEqual(_parse_search_query(query)["has_ability_kinds"], ["poke-power"])
        for query in ("has:pokemon-power", "has:pokémon-power", "has:Pokémon-Power"):
            self.assertEqual(_parse_search_query(query)["has_ability_kinds"], ["pokemon-power"])
        self.assertEqual(_resolve_has_ability_kind("poké-body"), "poke-body")
        self.assertEqual(_resolve_has_ability_kind("Pokémon Power"), "pokemon-power")
        from spelltag_oracle_tags import _normalize_slug as oracle_slug
        from spelltag_art_tags import _normalize_slug as art_slug

        self.assertEqual(oracle_slug("Pokémon"), "pokemon")
        self.assertEqual(art_slug("pokémon"), "pokemon")


if __name__ == "__main__":
    unittest.main()
