#!/usr/bin/env python3
"""Check the Home Assistant internals Nudge relies on, against an installed HA version.

Run it after each Home Assistant release, in an environment with that version installed
(plus its conversation requirements: hassil, home-assistant-intents, gazetteer-matcher):
    python scripts/ha_compat_check.py
Needed because the pytest-homeassistant-custom-component harness lags behind HA releases:
HA 2026.12 moved the zone list into a ZoneData wrapper, which only showed on a real install.
"""
import homeassistant  # first: 2026.12 aliases httpx on import
import inspect, sys
from homeassistant.const import __version__
ok = True
def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("OK  " if cond else "FAIL") + "  " + what)
print("Home Assistant", __version__)
# assist.py: sentence triggers
from homeassistant.components.conversation.agent_manager import get_agent_manager, AgentManager
check("conversation AgentManager.register_trigger(sentences, callback)", AgentManager.register_trigger.__code__.co_varnames[1:3] == ("sentences", "trigger_callback"))
import homeassistant.components.conversation.trigger as trig
src = inspect.getsource(trig)
check("trigger callback gets (user_input, result) and returns the reply", "Callable[\n    [ConversationInput, RecognizeResult], Awaitable[str | None]" in src)
# places.py: zone list
import homeassistant.components.zone as zone
zsrc = inspect.getsource(zone)
check("zone: hass.data['zone'] holds .storage_collection (ZoneData) or the collection", "storage_collection" in zsrc)
check("zone storage collection has async_create_item", hasattr(zone.ZoneStorageCollection, "async_create_item"))
check("zone CREATE_FIELDS accept name/latitude/longitude/radius/icon", all(k in zsrc for k in ("CONF_RADIUS", "CONF_ICON", "CONF_LATITUDE")))
# engine.py
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
check("Store.async_delay_save / async_save", hasattr(Store, "async_delay_save") and hasattr(Store, "async_save"))
import homeassistant.components.todo as todo
import pathlib
tsrc = (pathlib.Path(todo.__file__).parent / "services.yaml").read_text()
for svc in ("get_items", "add_item", "update_item"):
    check(f"todo.{svc} service", f"\n{svc}:" in "\n" + tsrc)
# config_flow / options
from homeassistant.config_entries import OptionsFlow, ConfigFlowResult
check("OptionsFlow.config_entry (no __init__ needed)", "config_entry" in inspect.getsource(OptionsFlow))
from homeassistant.helpers import selector
for s in ("TimeSelector", "BooleanSelector", "NumberSelector", "TextSelector", "SelectSelector", "EntitySelector"):
    check(f"selector.{s}", hasattr(selector, s))
# brands, diagnostics, http helpers
import homeassistant.components.brands as brands
check("brand/ folder of custom integrations is served", "_serve_from_custom_integration" in inspect.getsource(brands))
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.location import distance
check("helpers: redact, httpx client, aiohttp session, distance", True)
# panel.py: the sidebar screen
import homeassistant.components.panel_custom as pc
import homeassistant.components.frontend as fe
from homeassistant.components.http import StaticPathConfig
psig = inspect.signature(pc.async_register_panel).parameters
check("panel_custom.async_register_panel(frontend_url_path, webcomponent_name, sidebar_title, sidebar_icon, module_url, require_admin)", all(k in psig for k in ("frontend_url_path", "webcomponent_name", "sidebar_title", "sidebar_icon", "module_url", "require_admin")))
check("frontend.DATA_PANELS + async_remove_panel", hasattr(fe, "DATA_PANELS") and hasattr(fe, "async_remove_panel"))
check("frontend.add_extra_js_url(hass, url) (the quick-add card)", list(inspect.signature(fe.add_extra_js_url).parameters)[:2] == ["hass", "url"])
check("http StaticPathConfig(url_path, path, cache_headers)", all(k in inspect.signature(StaticPathConfig).parameters for k in ("url_path", "path", "cache_headers")))
print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
