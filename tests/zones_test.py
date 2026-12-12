"""Auto zones: look the place up, ask on the phone, create a real zone."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.nudge import places
from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}
COSTCO = places.Found("Costco Wholesale", "Costco Wholesale, 1200 Main Street, Springfield", 41.95, -87.71, 3400.0)


@pytest.fixture
async def zones(hass: HomeAssistant):
    """The real zone integration, so created zones are real zone entities."""
    hass.config.latitude, hass.config.longitude = 41.9, -87.7
    assert await async_setup_component(hass, "zone", {})
    await hass.async_block_till_done()


async def setup(hass, world, items, options=None):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def tap(hass, action):
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()


async def move(hass, state, **attrs):
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, {**old.attributes, **attrs})
    await hass.async_block_till_done()


async def test_found_use_it(hass, world, zones, fake_openstreetmap):
    fake_openstreetmap.found = COSTCO
    eng = await setup(hass, world, [{"uid": "c", "summary": "Buy batteries when I get to Costco"}])
    assert fake_openstreetmap.queries == ["costco"]
    ask = world.shown[-1]
    assert ask["title"] == "📍 Where is Costco?"
    assert "Costco Wholesale, 1200 Main Street" in ask["message"] and "2.1 mi" in ask["message"]
    assert [a["title"] for a in ask["data"]["actions"]] == ["✅ Use it", "📍 I'm here now", "🗺️ Pick on map"]
    # Pick on map opens the Nudge screen in the app with the map up (URI: nothing comes
    # back to HA), and the notification is sticky, so the question is still there afterwards.
    map_btn = ask["data"]["actions"][2]
    assert map_btn["action"] == "URI" and map_btn["uri"] == "/nudge?pick=c"
    assert ask["data"]["sticky"] is True and ask["data"]["clickAction"] == map_btn["uri"]
    await tap(hass, "NUDGE_ZONE_USE::c")
    zone = next(s for s in hass.states.async_all("zone") if s.name == "Costco")
    assert zone.attributes["latitude"] == 41.95 and zone.attributes["radius"] == 150
    assert eng.reminders["c"]["zones"] == [zone.entity_id]
    assert "nudge-zone-c" in world.cleared
    assert world.shown[-1]["title"] == "📍 Saved the “Costco” zone"
    assert [e["event"] for e in eng.claude.log if e["event"].startswith("zone")] == ["zone_lookup", "zone_created"]
    await move(hass, "Costco")  # and now it works like any zone
    assert world.shown[-1]["title"] == "📍 Arrived at Costco" and world.shown[-1]["message"] == "Buy batteries"


async def test_not_found_im_here_now_fires(hass, world, zones, fake_openstreetmap):
    eng = await setup(hass, world, [{"uid": "m", "summary": "Return the dish when I get to mom's house"}])
    ask = world.shown[-1]
    assert ask["title"] == "📍 Where is Mom's House?"
    assert [a["title"] for a in ask["data"]["actions"]] == ["📍 I'm here now", "🗺️ Pick on map"]
    assert ask["data"]["clickAction"] == "/nudge?pick=m"
    await move(hass, "not_home", latitude=41.8, longitude=-87.6)
    await tap(hass, "NUDGE_ZONE_HERE::m")
    zone = next(s for s in hass.states.async_all("zone") if s.name == "Mom's House")
    assert (zone.attributes["latitude"], zone.attributes["longitude"]) == (41.8, -87.6)
    fired = [n for n in world.shown if n["title"].startswith("📍 Arrived")]
    assert fired and fired[0]["message"] == "Return the dish"  # you're there: reminded right away
    assert eng.reminders["m"]["state"] == "firing"


async def test_one_question_per_place(hass, world, zones, fake_openstreetmap):
    fake_openstreetmap.found = COSTCO
    eng = await setup(
        hass, world,
        [{"uid": "a", "summary": "Buy batteries when I get to Costco"}, {"uid": "b", "summary": "Buy tea when I get to Costco"}],
    )
    asks = [n for n in world.shown if n["title"] == "📍 Where is Costco?"]
    # Asked once, then shown again (same notification, buzzing) when the second task
    # arrived, so it never arrives silently; the last one lists both tasks.
    assert len(asks) == 2 and len({n["data"]["tag"] for n in asks}) == 1
    assert "\u201cBuy batteries\u201d and \u201cBuy tea\u201d" in asks[-1]["message"] or "\u201cBuy tea\u201d and \u201cBuy batteries\u201d" in asks[-1]["message"]
    assert asks[-1]["data"]["alert_once"] is False
    asked = next(u for u in ("a", "b") if eng.reminders[u].get("suggestion"))
    await tap(hass, f"NUDGE_ZONE_USE::{asked}")
    assert eng.reminders["a"]["zones"] and eng.reminders["b"]["zones"]  # one zone fixes both


async def test_lookup_off_or_failing(hass, world, zones, fake_openstreetmap):
    await setup(hass, world, [{"uid": "x", "summary": "Buy tea when I get to Costco"}], options={"auto_zones": False})
    assert fake_openstreetmap.queries == []
    assert [a["title"] for a in world.shown[-1]["data"]["actions"]] == ["📍 I'm here now", "🗺️ Pick on map"]


async def test_lookup_error_logged(hass, world, zones, fake_openstreetmap):
    fake_openstreetmap.found = TimeoutError()
    eng = await setup(hass, world, [{"uid": "x", "summary": "Buy tea when I get to Costco"}])
    assert [a["title"] for a in world.shown[-1]["data"]["actions"]] == ["📍 I'm here now", "🗺️ Pick on map"]
    assert eng.claude.log[-1]["event"] == "zone_lookup" and eng.claude.log[-1]["error"] == "TimeoutError"


async def test_no_location_for_im_here(hass, world, zones, fake_openstreetmap):
    eng = await setup(hass, world, [{"uid": "m", "summary": "Return the dish when I get to mom's house"}])
    await tap(hass, "NUDGE_ZONE_HERE::m")
    assert world.shown[-1]["title"] == "Nudge: couldn't read your location"
    assert not any(s.name == "Mom's House" for s in hass.states.async_all("zone"))


async def test_name_taken_gets_number(hass, world, zones, fake_openstreetmap):
    created = await places.async_create_zone(hass, "Gym", 41.0, -87.0, 150)
    assert created == "Gym 2"  # the conftest already has a "Gym" zone


async def test_nominatim_request(hass, aioclient_mock):
    """The real lookup function: request shape, nearest match, radius limit."""
    from importlib import reload

    real = reload(places)  # undo the conftest fake for this one test
    aioclient_mock.get(
        real.NOMINATIM_URL,
        json=[
            {"lat": "42.30", "lon": "-87.70", "name": "Costco Far", "display_name": "Costco Far, Somewhere"},
            {"lat": "41.95", "lon": "-87.71", "name": "Costco Wholesale", "display_name": "Costco Wholesale, 1200, Main Street, Springfield, IL"},
            {"lat": "45.00", "lon": "-80.00", "name": "Way too far", "display_name": "x"},
            {"lat": "41.905", "lon": "-87.70", "name": "Costco Gasoline", "display_name": "Costco Gasoline, 1, Main"},
        ],
    )
    found = await real.async_find(hass, "Costco Wholesale", 41.9, -87.7, 30)
    assert found.name == "Costco Wholesale" and found.label == "Costco Wholesale, 1200, Main Street"
    assert 5000 < found.distance_m < 6500
    _method, url, _data, headers = aioclient_mock.mock_calls[0]
    assert url.query["q"] == "Costco Wholesale" and url.query["bounded"] == "1" and url.query["format"] == "jsonv2"
    assert "Nudge-HomeAssistant" in headers["User-Agent"]



def test_exact_name_beats_closer_partial():
    store = places.Found("Costco", "Costco, Ashland", 0, 0, 3000)
    gas = places.Found("Costco Gasoline", "Costco Gasoline, Ashland", 0, 0, 2000)
    assert min([gas, store], key=lambda f: places._rank(f, "costco")) is store



async def test_unanswered_question_shown_again_after_restart(hass, world, zones, fake_openstreetmap):
    fake_openstreetmap.found = COSTCO
    world.items = [{"uid": "c", "summary": "Buy batteries when I get to Costco"}]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert sum(n["title"] == "📍 Where is Costco?" for n in world.shown) == 1
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    asks = [n for n in world.shown if n["title"] == "📍 Where is Costco?"]
    assert len(asks) == 2 and asks[1]["data"]["alert_once"] is True
    assert fake_openstreetmap.queries == ["costco"]  # shown again from the stored result, no new search



async def test_repeated_taps_make_one_zone(hass, world, zones, fake_openstreetmap):
    """A real phone delivered each tap 8 times; both buttons may be tapped too."""
    import asyncio

    fake_openstreetmap.found = COSTCO
    await setup(hass, world, [{"uid": "c", "summary": "Buy batteries when I get to Costco"}])
    await move(hass, "not_home", latitude=41.8, longitude=-87.6)
    for action in ["NUDGE_ZONE_USE::c"] * 8 + ["NUDGE_ZONE_HERE::c"] * 8:
        hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    costco = [s for s in hass.states.async_all("zone") if s.name.startswith("Costco")]
    assert [s.name for s in costco] == ["Costco"]
    assert costco[0].attributes["latitude"] == 41.95  # the first tap (Use it) won


async def test_zone_list_from_2026_12(hass, zones):
    """HA 2026.12 keeps the zone list in a ZoneData wrapper (.storage_collection)."""
    from types import SimpleNamespace

    real = hass.data["zone"]
    collection = getattr(real, "storage_collection", real)
    hass.data["zone"] = SimpleNamespace(storage_collection=collection)
    try:
        assert places.zone_collection(hass) is collection
        assert await places.async_create_zone(hass, "Costco", 41.95, -87.71, 150) == "Costco"
        await hass.async_block_till_done()
        assert any(s.name == "Costco" for s in hass.states.async_all("zone"))
    finally:
        hass.data["zone"] = real
