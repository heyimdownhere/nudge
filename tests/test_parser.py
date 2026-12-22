"""Run with: python3 -m unittest discover tests"""

import importlib.util
import pathlib
import sys
import unittest

_PATH = pathlib.Path(__file__).parents[1] / "custom_components" / "nudge" / "parser.py"
_spec = importlib.util.spec_from_file_location("nudge_parser", _PATH)
parser = importlib.util.module_from_spec(_spec)
sys.modules["nudge_parser"] = parser
_spec.loader.exec_module(parser)


class ParseTest(unittest.TestCase):
    def check(self, title, text, place, event="arrive", priority="normal"):
        self.assertEqual(parser.parse(title), parser.Parsed(text, place, event, priority), title)

    def test_what_gemini_saves(self):
        self.check("Buy milk when I get home", "Buy milk", "home")

    def test_places(self):
        self.check("Top up travel card when I get to the train", "Top up travel card", "train")
        self.check("Pack shoes when I get to the gym", "Pack shoes", "gym")
        self.check("Email Dave when I get to work", "Email Dave", "work")
        self.check("call mum when I arrive at the office", "Call mum", "work")
        self.check("Feed cat when I'm home", "Feed cat", "home")
        self.check("Feed cat when I get back home", "Feed cat", "home")
        self.check("Print ticket when I get to the train station.", "Print ticket", "train")
        self.check("Buy eggs when I get to Tesco", "Buy eggs", "tesco")

    def test_leave(self):
        self.check("Take the bins out when I leave home", "Take the bins out", "home", "leave")
        self.check("Grab keys before I leave work", "Grab keys", "work", "leave")

    def test_priority(self):
        self.check("Urgent take pills when I get home", "Take pills", "home", priority="urgent")
        self.check("Pay rent when I get home, important", "Pay rent", "home", priority="high")
        self.check("Water plants when I get home low priority", "Water plants", "home", priority="low")
        # Gemini often keeps a colon or dash after the word (README: "Urgent: ...")
        self.check("Urgent: take pills when I get home", "Take pills", "home", priority="urgent")
        self.check("Important - pay rent when I get home", "Pay rent", "home", priority="high")
        self.check("Important\u2014pay rent when I get home", "Pay rent", "home", priority="high")

    def test_prefix_stripped(self):
        self.check("Remind me to buy milk when I get home", "Buy milk", "home")

    def test_more_phrasings(self):
        self.check("Buy milk when I get back", "Buy milk", "home")
        self.check("Buy milk next time I'm at Target", "Buy milk", "target")
        self.check("Buy milk the next time I'm at the gym", "Buy milk", "gym")
        self.check("Buy milk when I get to my apartment", "Buy milk", "apartment")
        self.check("Buy milk when I get to my place", "Buy milk", "home")
        self.check("Buy milk when I get home tonight", "Buy milk", "home")
        self.check("Buy milk when I get to work this morning", "Buy milk", "work")
        self.check("Buy milk as I leave work", "Buy milk", "work", event="leave")
        self.check("Buy milk when I'm leaving work", "Buy milk", "work", event="leave")
        self.check("Buy milk as I'm leaving the gym", "Buy milk", "gym", event="leave")
        self.check("Pick up gas when I get home", "Pick up gas", "home")  # "as" inside "gas"
        self.check("Get stamps when I get to Mike's work", "Get stamps", "mike's work")

    def test_over_at(self):
        self.check("Grab coffee beans once I'm over at the coffee place", "Grab coffee beans", "coffee place")
        self.check("Get gas when I'm down at the station", "Get gas", "train")

    def test_gemini_rewrites_without_i(self):
        # What Gemini actually saved on 2026-12-12 for "remind me to test Nudge when I leave home"
        self.check("Test Nudge when leaving home", "Test Nudge", "home", event="leave")
        self.check("Buy milk upon arriving home", "Buy milk", "home")
        self.check("Buy milk when arriving at the gym", "Buy milk", "gym")
        self.check("Buy milk when getting home", "Buy milk", "home")
        self.check("Buy milk when getting back", "Buy milk", "home")
        self.check("Buy milk when at the gym", "Buy milk", "gym")
        self.check("Buy milk when back home", "Buy milk", "home")
        self.check("Buy milk on leaving work", "Buy milk", "work", event="leave")
        self.check("Lock the door before leaving the house", "Lock the door", "home", event="leave")

    def test_not_a_location_reminder(self):
        for title in ("Buy milk", "Call mum tomorrow at 6", "when I get home", "Buy milk when I"):
            self.assertIsNone(parser.parse(title), title)


class DaysTest(unittest.TestCase):
    WEEKDAYS = (0, 1, 2, 3, 4)

    def days(self, title):
        r = parser.parse(title)
        self.assertIsNotNone(r, title)
        return r.text, r.place, r.days

    def test_days_at_the_end(self):
        self.assertEqual(self.days("Email Dave when I get to work on weekdays"), ("Email Dave", "work", self.WEEKDAYS))
        self.assertEqual(self.days("Email Dave when arriving at work on weekdays"), ("Email Dave", "work", self.WEEKDAYS))
        self.assertEqual(self.days("Email Dave when I get to work, weekdays only."), ("Email Dave", "work", self.WEEKDAYS))
        self.assertEqual(self.days("Call mum when I get home during the week"), ("Call mum", "home", self.WEEKDAYS))
        self.assertEqual(self.days("Mow the lawn when I get home at the weekend"), ("Mow the lawn", "home", (5, 6)))
        self.assertEqual(self.days("Mow the lawn when I get home on weekends"), ("Mow the lawn", "home", (5, 6)))
        self.assertEqual(self.days("Buy milk when I get home every Monday or Thursday"), ("Buy milk", "home", (0, 3)))
        self.assertEqual(
            self.days("Pick up kids when I get to school on Monday, Wednesday, and Friday"), ("Pick up kids", "school", (0, 2, 4))
        )
        # The part of the day is dropped, as "tonight" is.
        self.assertEqual(self.days("Bins out when I leave home on Thursday nights"), ("Bins out", "home", (3,)))

    def test_days_before_the_trigger_or_first(self):
        self.assertEqual(self.days("Gym bag on Mondays when I leave home"), ("Gym bag", "home", (0,)))
        self.assertEqual(self.days("On weekdays, remind me to email Dave when I get to work"), ("Email Dave", "work", self.WEEKDAYS))

    def test_with_priority(self):
        r = parser.parse("Urgent: take pills when I get home on weekdays")
        self.assertEqual((r.text, r.priority, r.days), ("Take pills", "urgent", self.WEEKDAYS))

    def test_not_days(self):
        # Needs "on", "every", "only"...: a place or a task that merely contains a day stays as it is.
        self.assertEqual(self.days("Buy wings when I get to TGI Fridays"), ("Buy wings", "tgi fridays", ()))
        self.assertEqual(self.days("Plan the weekend when I get home"), ("Plan the weekend", "home", ()))
        self.assertEqual(self.days("Buy milk when I get home"), ("Buy milk", "home", ()))
        self.assertIsNone(parser.parse("Call mum at the weekend"))
        self.assertIsNone(parser.parse_list_item("Call mum at the weekend"))

    def test_label(self):
        label = parser.days_label
        self.assertEqual(label(self.WEEKDAYS), "weekdays")
        self.assertEqual(label([6, 5]), "weekends")
        self.assertEqual(label((0,)), "Mondays")
        self.assertEqual(label((0, 2, 4)), "Mondays, Wednesdays and Fridays")
        self.assertEqual(label(()), "")
        self.assertEqual(label(None), "")
        self.assertEqual(label(range(7)), "")


class MatchZonesTest(unittest.TestCase):
    ZONES = {
        "zone.home": "Home",
        "zone.work": "Office",
        "zone.gym": "PureGym",
        "zone.train_central": "Train - Central",
        "zone.westfield_station": "Westfield Station",
        "zone.tesco": "Tesco Extra",
    }

    def test_matching(self):
        m = parser.match_zones
        self.assertEqual(m("home", self.ZONES), ["zone.home"])
        self.assertEqual(m("work", self.ZONES), ["zone.work"])
        self.assertEqual(m("gym", self.ZONES), ["zone.gym"])
        self.assertEqual(m("train", self.ZONES), ["zone.train_central", "zone.westfield_station"])
        self.assertEqual(m("tesco", self.ZONES), ["zone.tesco"])
        self.assertEqual(m("aldi", self.ZONES), [])


if __name__ == "__main__":
    unittest.main()


class ListItemTest(unittest.TestCase):
    def item(self, title):
        r = parser.parse_list_item(title)
        return (r.text, r.place) if r else None

    def test_items(self):
        self.assertEqual(self.item("Batteries at Costco"), ("Batteries", "costco"))
        self.assertEqual(self.item("Get batteries at Costco"), ("Get batteries", "costco"))  # what Gemini saves
        self.assertEqual(self.item("Paper towels at the store"), ("Paper towels", "store"))
        self.assertEqual(self.item("Print the report at work"), ("Print the report", "work"))
        self.assertEqual(self.item("Return the dish at Mom's house"), ("Return the dish", "mom's house"))
        self.assertEqual(self.item("Pick up the package @ the post office"), ("Pick up the package", "post office"))

    def test_not_items(self):
        for title in (
            "Call mom at 6", "Meeting at 3:30", "Dinner at noon", "Call Mike at lunch", "Pay rent at the end of the month",
            "Look at the car", "Get better at chess", "Check the oven at once", "Call at night", "Run at least 2 miles",
            "Batteries when I get to Costco",  # a reminder, not a list item
            "Renew passport", "Gym at five", "Dentist at Tuesday 3pm",
        ):
            self.assertIsNone(parser.parse_list_item(title), title)
