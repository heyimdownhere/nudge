"""The Nudge sidebar screen: one page with every open reminder, Done/Snooze buttons and quick add.

The page itself is frontend/nudge-panel.js (a plain web component, no build step). It reads
the reminders sensor through the frontend's live state, so it updates the moment Nudge does,
and acts through the nudge.done / nudge.snooze services and todo.add_item.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_PATH = "nudge"  # sidebar page: /nudge
STATIC_URL = "/nudge_static"
_STATIC_KEY = f"{DOMAIN}_static_registered"  # static paths can't be removed: register once per run


async def async_register(hass: HomeAssistant, version: str) -> None:
    if "frontend" not in hass.config.components or hass.http is None:
        _LOGGER.debug("No frontend here (tests, or a headless setup): no sidebar screen")
        return
    if not hass.data.get(_STATIC_KEY):
        folder = Path(__file__).parent / "frontend"
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(folder), cache_headers=False)])
        hass.data[_STATIC_KEY] = True
    if URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=URL_PATH,
        webcomponent_name="nudge-panel",
        sidebar_title="Nudge",
        sidebar_icon="mdi:map-marker-alert",
        module_url=f"{STATIC_URL}/nudge-panel.js?v={version}",  # version busts the phone app's cache
        require_admin=False,
    )
    _LOGGER.debug("Sidebar screen registered at /%s", URL_PATH)


def async_unregister(hass: HomeAssistant) -> None:
    if URL_PATH not in hass.data.get(frontend.DATA_PANELS, {}):
        return
    frontend.async_remove_panel(hass, URL_PATH)
