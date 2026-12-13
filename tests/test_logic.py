"""Run with: python3 -m unittest discover tests"""

import importlib.util
import json
import pathlib
import sys
import unittest

_DIR = pathlib.Path(__file__).parents[1] / "custom_components" / "nudge"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"nudge_{name}", _DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


logic = _load("logic")
const = _load("const")
HOME = {"home"}
TRAIN = {"Train - Central", "Westfield Station"}


class MovedTest(unittest.TestCase):
    def test_arrive(self):
        self.assertTrue(logic.moved("arrive", "not_home", "home", HOME))
        self.assertFalse(logic.moved("arrive", "home", "not_home", HOME))
        self.assertFalse(logic.moved("arrive", "Work", "not_home", HOME))

    def test_leave(self):
        self.assertTrue(logic.moved("leave", "home", "not_home", HOME))
        self.assertFalse(logic.moved("leave", "not_home", "home", HOME))

    def test_between_zones_of_one_place_is_not_a_new_arrival(self):
        self.assertFalse(logic.moved("arrive", "Train - Central", "Westfield Station", TRAIN))
        self.assertTrue(logic.moved("arrive", "Work", "Westfield Station", TRAIN))


class AlreadyThereTest(unittest.TestCase):
    def test_default_reminds_straight_away(self):
        self.assertTrue(logic.fires_when_added("arrive", "home", HOME, logic.ALREADY_THERE_NOW))
        self.assertTrue(logic.fires_when_added("arrive", "Westfield Station", TRAIN, "now"))

    def test_wait_for_next_arrival(self):
        self.assertFalse(logic.fires_when_added("arrive", "home", HOME, logic.ALREADY_THERE_NEXT))

    def test_not_there(self):
        self.assertFalse(logic.fires_when_added("arrive", "not_home", HOME, "now"))
        self.assertFalse(logic.fires_when_added("arrive", None, HOME, "now"))

    def test_leave_reminders_wait_for_leaving(self):
        self.assertFalse(logic.fires_when_added("leave", "home", HOME, "now"))
        self.assertFalse(logic.fires_when_added("leave", "not_home", HOME, "now"))


class RepeatTest(unittest.TestCase):
    DEFAULTS = {p: c["repeat"] for p, c in const.PRIORITY.items()}

    def test_defaults(self):
        r = logic.repeat_minutes
        self.assertIsNone(r("low", self.DEFAULTS, {}))
        self.assertEqual(r("normal", self.DEFAULTS, {}), 60)
        self.assertEqual(r("high", self.DEFAULTS, {}), 15)
        self.assertEqual(r("urgent", self.DEFAULTS, {}), 5)

    def test_options_override(self):
        r = logic.repeat_minutes
        self.assertEqual(r("normal", self.DEFAULTS, {"repeat_normal": 30}), 30)
        self.assertEqual(r("normal", self.DEFAULTS, {"repeat_normal": 30.0}), 30)
        self.assertEqual(r("low", self.DEFAULTS, {"repeat_low": 120}), 120)
        self.assertIsNone(r("urgent", self.DEFAULTS, {"repeat_urgent": 0}), "0 means remind once")


class StringsTest(unittest.TestCase):
    def setUp(self):
        self.strings = json.loads((_DIR / "strings.json").read_text())

    def test_english_translation_matches_strings(self):
        self.assertEqual(json.loads((_DIR / "translations" / "en.json").read_text()), self.strings)

    def test_every_option_has_a_label_and_help(self):
        keys = {
            const.CONF_NOTIFY,
            const.CONF_ALREADY_THERE,
            const.CONF_SNOOZE,
            *(const.CONF_REPEAT.format(p) for p in const.PRIORITY),
        }
        step = self.strings["options"]["step"]["init"]
        self.assertEqual(set(step["data"]), keys)
        self.assertEqual(set(step["data_description"]), keys)

    def test_every_already_there_choice_has_a_label(self):
        labels = self.strings["selector"][const.CONF_ALREADY_THERE]["options"]
        self.assertEqual(set(labels), set(logic.ALREADY_THERE_CHOICES))


if __name__ == "__main__":
    unittest.main()
