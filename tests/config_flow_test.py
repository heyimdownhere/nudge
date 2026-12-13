"""Setup and options in the UI."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.nudge.const import DOMAIN


async def test_setup_picks_the_persons_phone(hass: HomeAssistant, world):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"todo_entity": "todo.my_tasks", "person": "person.sam"}
    )
    assert result["step_id"] == "phone"
    default = next(k.default() for k in result["data_schema"].schema if k == "notify_service")
    assert default == "mobile_app_s25ultra"  # the phone, not the watch
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"notify_service": default})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Nudge (Sam)"
    assert result["data"] == {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def test_options(hass: HomeAssistant, world):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"repeat_normal": 30.0, "repeat_high": 10, "repeat_urgent": 2, "snooze_minutes": 20, "already_there": "now"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["repeat_normal"] == 30
    eng = hass.data[DOMAIN][entry.entry_id]  # reloaded with the new options
    assert eng.repeat["normal"] == 30 and eng.already_there == "now"
