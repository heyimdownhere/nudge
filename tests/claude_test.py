"""Claude fallback: rule misses are logged, Claude (faked here) is asked once per wording."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.nudge import claude as claude_mod
from custom_components.nudge.claude import MODEL, ClaudeError, ClaudeFallback, async_classify
from custom_components.nudge.const import DOMAIN
from custom_components.nudge.diagnostics import async_get_config_entry_diagnostics

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}
ODD = "Coffee place: grab beans for the weekend"  # no trigger words: the rules can't read it
PLAIN = "Renew passport"


def reminder(text, place, event="arrive", priority="normal"):
    return {"is_location_reminder": True, "text": text, "place": place, "event": event, "priority": priority}


NOT_ONE = {"is_location_reminder": False, "text": "", "place": "", "event": "arrive", "priority": "normal"}


@pytest.fixture
def fake_claude(monkeypatch):
    """Replace the API call: answers[summary] -> dict or Exception. Records every call."""
    calls: list[str] = []
    answers: dict = {}

    async def classify(hass, client, summary):
        calls.append(summary)
        ans = answers.get(summary, NOT_ONE)
        if isinstance(ans, Exception):
            raise ans
        return ans, 400, 40

    async def no_client(self):
        return None

    monkeypatch.setattr(claude_mod, "async_classify", classify)
    monkeypatch.setattr(ClaudeFallback, "_get_client", no_client)
    return SimpleNamespace(calls=calls, answers=answers)


async def setup(hass, world, items, options=None):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def eng(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


async def test_rule_miss_logged_without_key(hass, world, fake_claude):
    entry = await setup(hass, world, [{"uid": "p", "summary": PLAIN}])
    log = eng(hass, entry).claude.log
    assert [(e["event"], e["summary"], e["claude"]) for e in log] == [("rule_miss", PLAIN, "off (no API key)")]
    assert fake_claude.calls == []
    attrs = hass.states.get("sensor.nudge_reminders").attributes
    assert attrs["claude_fallback"] == "off" and attrs["recent_rule_misses"][0]["summary"] == PLAIN


async def test_claude_finds_reminder_rules_missed(hass, world, fake_claude):
    fake_claude.answers[ODD] = reminder("Grab coffee beans", "the coffee place")
    hass.states.async_set("zone.coffee_place", "0", {"friendly_name": "Coffee Place"})
    entry = await setup(hass, world, [{"uid": "c", "summary": ODD}, {"uid": "p", "summary": PLAIN}], options={"claude_api_key": "k"})
    e = eng(hass, entry)
    assert sorted(fake_claude.calls) == sorted([ODD, PLAIN])
    rem = e.reminders["c"]
    assert (rem["text"], rem["place"], rem["zones"]) == ("Grab coffee beans", "coffee place", ["zone.coffee_place"])
    assert "p" not in e.reminders
    events = [x["event"] for x in e.claude.log]
    assert events.count("rule_miss") == 2 and events.count("claude_answer") == 2
    answer = next(x for x in e.claude.log if x["event"] == "claude_answer" and x["summary"] == ODD)
    assert answer["reminder"] is True and answer["model"] == MODEL and answer["cost_usd"] == pytest.approx(400 * 0.1e-6 + 40 * 0.5e-6)
    assert e.claude.today["calls"] == 2
    # Asked once per wording: later syncs and restarts use the cached answer.
    await e.async_sync()
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 2
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 2 and "c" in eng(hass, entry).reminders
    # Renamed: asked again.
    world.items[1] = {"uid": "p", "summary": PLAIN + " soon"}
    await eng(hass, entry).async_sync()
    await hass.async_block_till_done()
    assert fake_claude.calls[-1] == PLAIN + " soon"


async def test_error_logged_and_retried_after_an_hour(hass, world, fake_claude, freezer):
    fake_claude.answers[PLAIN] = ClaudeError("could not reach the Claude API")
    entry = await setup(hass, world, [{"uid": "p", "summary": PLAIN}], options={"claude_api_key": "k"})
    e = eng(hass, entry)
    assert [x["event"] for x in e.claude.log] == ["rule_miss", "problem", "claude_error"]  # problem: also in the HA log
    assert e.claude.log[-1]["error"] == "could not reach the Claude API"
    await e.async_sync()
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 1  # not before an hour
    del fake_claude.answers[PLAIN]
    freezer.tick(timedelta(minutes=61))
    await e.async_sync()
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 2 and e.claude.log[-1]["event"] == "claude_answer"


async def test_daily_cap(hass, world, fake_claude):
    entry = await setup(
        hass, world, [{"uid": "a", "summary": "Thing one"}, {"uid": "b", "summary": "Thing two"}],
        options={"claude_api_key": "k", "claude_daily_cap": 1},
    )
    e = eng(hass, entry)
    assert len(fake_claude.calls) == 1
    assert any(x["event"] == "cap_reached" for x in e.claude.log)
    await e.async_sync()
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 1


async def test_cap_zero_means_off(hass, world, fake_claude):
    await setup(hass, world, [{"uid": "p", "summary": PLAIN}], options={"claude_api_key": "k", "claude_daily_cap": 0})
    assert fake_claude.calls == []


async def test_diagnostics_hide_the_key(hass, world, fake_claude):
    entry = await setup(hass, world, [{"uid": "p", "summary": PLAIN}], options={"claude_api_key": "secret-key"})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "secret-key" not in str(diag)
    assert diag["claude"]["log"][0]["event"] == "rule_miss"


# -- the real request/response handling, against a fake client -----------------


class FakeMessages:
    def __init__(self, result):
        self.result, self.kwargs = result, None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def response(text, stop="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)], stop_reason=stop, usage=SimpleNamespace(input_tokens=420, output_tokens=38)
    )


async def test_classify_request_and_answer(hass):
    msgs = FakeMessages(response('{"is_location_reminder": true, "text": "buy milk", "place": "home", "event": "arrive", "priority": "high"}'))
    answer, tin, tout = await async_classify(hass, SimpleNamespace(messages=msgs), "Buy milk on arrival at home!!")
    assert answer["place"] == "home" and (tin, tout) == (420, 38)
    kw = msgs.kwargs
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["thinking"] == {"type": "disabled"}
    assert kw["output_config"]["effort"] == "low" and kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["messages"][0]["content"] == "<todo_item>Buy milk on arrival at home!!</todo_item>"
    assert claude_mod.to_parsed(answer).text == "Buy milk"


def test_answer_with_a_time():
    parsed = claude_mod.to_parsed({**reminder("call mum", "home"), "after": "18:00", "before": ""})
    assert (parsed.after, parsed.before) == ("18:00", "")
    odd = claude_mod.to_parsed({**reminder("call mum", "home"), "after": "6 pm", "before": "25:00"})
    assert (odd.after, odd.before) == ("", "")  # not a time: no limit


async def test_classify_errors(hass):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    auth = anthropic.AuthenticationError("bad key", response=httpx.Response(401, request=req), body=None)
    with pytest.raises(ClaudeError, match="API key rejected"):
        await async_classify(hass, SimpleNamespace(messages=FakeMessages(auth)), "x")
    with pytest.raises(ClaudeError, match="declined"):
        await async_classify(hass, SimpleNamespace(messages=FakeMessages(response("", stop="refusal"))), "x")
    with pytest.raises(ClaudeError, match="unreadable"):
        await async_classify(hass, SimpleNamespace(messages=FakeMessages(response("not json"))), "x")


async def test_answers_from_older_prompt_are_asked_again(hass, world, fake_claude):
    """A prompt change (PROMPT_VERSION) re-checks cached answers; a reminder that turns
    out to be a plain errand is dropped."""
    errand = "Go to the store for Greek yogurt sauce"
    entry = await setup(hass, world, [{"uid": "g", "summary": errand}], options={"claude_api_key": "k"})
    e = eng(hass, entry)
    # As if version 1 of the prompt had called this a reminder, and it is one now:
    e.claude.cache["g"] = {"summary": errand, "answer": reminder("Buy Greek yogurt sauce", "store")}
    e.reminders["g"] = {
        "summary": errand, "text": "Buy Greek yogurt sauce", "place": "store", "event": "arrive",
        "priority": "normal", "zones": [], "state": "waiting", "next_at": None, "count": 0,
    }
    calls_before = len(fake_claude.calls)
    await e.async_sync()
    await hass.async_block_till_done()
    assert fake_claude.calls[calls_before:] == [errand]  # asked again with the new instructions
    assert e.claude.cache["g"]["prompt"] == claude_mod.PROMPT_VERSION
    assert "g" not in e.reminders



async def test_never_asks_twice_while_answering(hass, world, monkeypatch):
    """Syncs that run while Claude is still answering must not queue the same tasks again
    (on the real server one task was asked 6 times before this fix)."""
    import asyncio

    gate = asyncio.Event()
    calls: list[str] = []

    async def slow(hass_, client, summary):
        calls.append(summary)
        await gate.wait()
        return NOT_ONE, 400, 40

    async def no_client(self):
        return None

    monkeypatch.setattr(claude_mod, "async_classify", slow)
    monkeypatch.setattr(ClaudeFallback, "_get_client", no_client)
    world.items = [{"uid": "a", "summary": "Thing one"}, {"uid": "b", "summary": "Thing two"}]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options={"claude_api_key": "k"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    for _ in range(4):
        await eng(hass, entry).async_sync()
        await asyncio.sleep(0)
    gate.set()
    await hass.async_block_till_done()
    assert sorted(calls) == ["Thing one", "Thing two"]


async def test_same_wording_on_two_tasks_asks_once(hass, world, fake_claude):
    """A repeating Google task leaves several open copies with the same title (on the
    real server "feed Lily" was asked twice): one Claude call per wording, not per task."""
    entry = await setup(
        hass, world,
        [{"uid": "a", "summary": "feed Lily"}, {"uid": "b", "summary": "feed Lily"}, {"uid": "c", "summary": PLAIN}],
        options={"claude_api_key": "k"},
    )
    e = eng(hass, entry)
    assert sorted(fake_claude.calls) == sorted(["feed Lily", PLAIN])
    assert e.claude.cache["a"]["answer"] == e.claude.cache["b"]["answer"]
    # A new copy later (next repeat) reuses the answer too.
    world.items.append({"uid": "d", "summary": "feed Lily"})
    await e.async_sync()
    await hass.async_block_till_done()
    assert len(fake_claude.calls) == 2 and e.claude.today["calls"] == 2
