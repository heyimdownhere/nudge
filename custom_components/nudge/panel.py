"""The Nudge sidebar screen: one page with every open reminder, Done/Snooze buttons and quick add.

The page itself is frontend/nudge-panel.js (a plain web component, no build step). It reads
the reminders sensor and acts through Nudge's and the to-do list's services.

frontend/nudge-quick-add-card.js is the dashboard card. Home Assistant loads it on every page as an
extra module, so nobody has to add a dashboard resource by hand.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PANEL_URL

_LOGGER = logging.getLogger(__name__)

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
        # Stays until a restart, like the files: a card on a dashboard says that Nudge isn't
        # running, where Home Assistant would only say it doesn't know the card.
        frontend.add_extra_js_url(hass, f"{STATIC_URL}/nudge-quick-add-card.js?v={version}")
    if PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}):
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name="nudge-panel",
        sidebar_title="Nudge",
        sidebar_icon="mdi:map-marker-alert",
        module_url=f"{STATIC_URL}/nudge-panel.js?v={version}",  # version busts the phone app's cache
        require_admin=False,
    )
    _LOGGER.debug("Sidebar screen registered at /%s", PANEL_URL)


def async_unregister(hass: HomeAssistant) -> None:
    if PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}):
        frontend.async_remove_panel(hass, PANEL_URL)
