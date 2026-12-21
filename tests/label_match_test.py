"""Finding the project or category in a title (pure rules, no Home Assistant)."""

import pytest

from custom_components.nudge.label_match import match_label

PROJECTS = {
    "moonbase": ["moonbase", "moon crew"],
    "moonbase-studio": ["moonbase-studio"],
    "next-stop": ["next-stop"],
    "nudge": ["nudge"],
    "openpad": ["openpad"],
    "openhealth": ["openhealth"],
    "3d-models": ["3d-models"],
    "docs": ["docs"],
    "HA": ["HA"],
    "Second-Thought": ["Second-Thought"],
}
CATEGORIES = {n: [n] for n in ("Errands", "Chores", "Calls", "Shopping", "Work")}
GROUPS = {"project": PROJECTS, "category": CATEGORIES}


@pytest.mark.parametrize(
    ("title", "text", "name"),
    [
        ("Add a boss in moonbase", "Add a boss", "moonbase"),
        ("add a boss to moon base", "Add a boss", "moonbase"),
        ("Add a boss in Moon Bass.", "Add a boss", "moonbase"),
        ("Fix the menu for the moon crew", "Fix the menu", "moonbase"),
        ("Fix the menu in the moonbase project", "Fix the menu", "moonbase"),
        ("Export the sprites in moon base studio", "Export the sprites", "moonbase-studio"),
        ("Go to the next level in moonbase", "Go to the next level", "moonbase"),
        ("Show delays in next step", "Show delays", "next-stop"),
        ("Add a dark mode to open pad", "Add a dark mode", "openpad"),
        ("Make a hook in 3D models", "Make a hook", "3d-models"),
        ("Clean up the automations in HA", "Clean up the automations", "HA"),
        ("Block reddit in second thought", "Block reddit", "Second-Thought"),
        ("Moonbase: add a boss", "Add a boss", "moonbase"),
        ("Add milk to my shopping list", "Add milk", "Shopping"),
        ("Return the drill in errands", "Return the drill", "Errands"),
        ("Send the report to the work list", "Send the report", "Work"),
    ],
)
def test_finds_the_label(title, text, name):
    m = match_label(title, GROUPS)
    assert m is not None and (m.text, m.name) == (text, name)


@pytest.mark.parametrize(
    "title",
    [
        "Buy milk",
        "Bring the laptop to work",  # a place
        "Get ready for fudge",  # close to nudge, not close enough
        "Print the part for Alex for the car",
        "Work on Alex's phone charger",
        "Log a bug for the login failure",
        "Set up an easier way to see what books we have",
        "Check the food and water",
        "Look in the car",
        "Bring food to Han",  # "HA" is too short to match a close spelling
        "In moonbase",  # nothing to do
        "Add a boss in moonbase when I get home",  # the place rules take the end off first
        "Export it in moonbase studio at home",
    ],
)
def test_leaves_other_titles_alone(title):
    assert match_label(title, GROUPS) is None


def test_no_labels():
    assert match_label("Add a boss in moonbase", {}) is None
