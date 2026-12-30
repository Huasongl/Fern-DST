"""Standalone upstream coverage for the battle-song action boundary."""
import unittest

from executor.companion_tasks import (
    SAFE_USE_ITEMS, WATHGRITHR_BATTLESONGS, WATHGRITHR_INSTANT_SONGS,
    WATHGRITHR_SONG_SKILL_REQ, check_nextgen_safety, validate_nextgen_args,
    validate_nextgen_runtime_safety,
)


OP = "use_inventory_item"
AURA = "battlesong_durability"
TAUNT = "battlesong_instant_taunt"
REVIVE = "battlesong_instant_revive"


def snapshot(song, *, skills=(), **stage):
    return {
        "buddy": {"prefab": "wathgrithr", "inventory": {song: 1}},
        "character_skills": {"active": list(skills)},
        "wathgrithr_stage": {"inspiration": 25, "available_slots": 1, "active_songs": [], **stage},
    }


class CompanionBattleSongTests(unittest.TestCase):
    def check(self, song, obs, reason=None):
        args = validate_nextgen_args(OP, {"prefab": song})
        error = check_nextgen_safety(OP, args, obs)
        if reason is None:
            self.assertIsNone(error)
            self.assertIsNone(validate_nextgen_runtime_safety(OP, args, obs))
        else:
            self.assertEqual(error[0], reason)
            with self.assertRaisesRegex(ValueError, "^" + reason + ":"):
                validate_nextgen_runtime_safety(OP, args, obs)

    def test_exact_whitelist(self):
        self.assertEqual(WATHGRITHR_INSTANT_SONGS, {TAUNT, "battlesong_instant_panic", REVIVE})
        self.assertEqual(WATHGRITHR_BATTLESONGS, WATHGRITHR_INSTANT_SONGS | {
            AURA, "battlesong_healthgain", "battlesong_sanitygain", "battlesong_sanityaura",
            "battlesong_fireresistance", "battlesong_lunaraligned", "battlesong_shadowaligned",
        })
        self.assertEqual(WATHGRITHR_SONG_SKILL_REQ, {
            REVIVE: "wathgrithr_songs_revivewarrior",
            "battlesong_lunaraligned": "wathgrithr_allegiance_lunar",
            "battlesong_shadowaligned": "wathgrithr_allegiance_shadow",
        })
        self.assertTrue(WATHGRITHR_BATTLESONGS <= SAFE_USE_ITEMS)
        for prefab in ("battlesong_fake", "battlesong_container", AURA + "_extra"):
            with self.assertRaisesRegex(ValueError, "^not_in_use_whitelist:"):
                validate_nextgen_args(OP, {"prefab": prefab})

    def test_success_and_skill_gates(self):
        self.check(AURA, snapshot(AURA))
        self.check(TAUNT, snapshot(TAUNT, inspiration=30, active_songs=[AURA]))
        for song, skill in WATHGRITHR_SONG_SKILL_REQ.items():
            with self.subTest(song=song):
                self.check(song, snapshot(song), "skill_required")
                self.check(song, snapshot(song, skills=[skill]))

    def test_recheck_character_and_inventory(self):
        obs = snapshot(AURA)
        self.check(AURA, obs)
        for actor in ("wendy", "wickerbottom", None):
            obs["buddy"]["prefab"] = actor
            self.check(AURA, obs, "wathgrithr_only")
        obs = snapshot(AURA)
        obs["inventory"] = {AURA: 1}
        for inventory in ({}, {AURA: 0}, None):
            obs["buddy"]["inventory"] = inventory
            self.check(AURA, obs, "item_not_in_inventory")

    def test_aura_slots_and_duplicates(self):
        self.check(AURA, snapshot(AURA, inspiration=5, available_slots=0), "inspiration_too_low")
        self.check(AURA, snapshot(AURA, active_songs=["battlesong_healthgain"]), "song_slots_full")
        self.check(AURA, snapshot(AURA, active_songs=[AURA]), "song_already_active")

    def test_instant_observation_and_threshold(self):
        row = dict(prefab=TAUNT, cooldown_ready=False, can_sing=False, reason="inspiration_too_low")
        self.check(TAUNT, snapshot(TAUNT, carried_songs=[row]), "song_on_cooldown")
        row.update(cooldown_ready=True, reason="song_component_missing")
        self.check(TAUNT, snapshot(TAUNT, carried_songs=[row]), "song_component_missing")
        self.check(TAUNT, snapshot(TAUNT, inspiration=16.65), "inspiration_too_low")
        self.check(TAUNT, snapshot(TAUNT, inspiration=16.66))
        self.check(TAUNT, snapshot(TAUNT, inspiration=5, skills=["wathgrithr_songs_instantsong_cd"]))

    def test_books_and_sewing_unchanged(self):
        book = "book_horticulture"
        obs = snapshot(book)
        self.check(book, obs, "book_requires_wickerbottom")
        obs["buddy"]["prefab"] = "wickerbottom"
        self.check(book, obs)
        self.check("sewing_kit", snapshot("sewing_kit"))
        with self.assertRaisesRegex(ValueError, "invalid_target_guid"):
            validate_nextgen_args(OP, {"prefab": "sewing_kit", "target_guid": 0})
