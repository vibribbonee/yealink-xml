"""The setup and Configure forms, with their folded sections."""
from __future__ import annotations

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.yealink_xml.const import DOMAIN

BASE = {
    "profile_name": "Bedroom phone",
    "profile_id": "bedroom",
    "username": "phone",
    "password": "secret12",
    "base_url": "http://192.0.2.50:8123",
    "entities": ["light.desk"],
}


async def _start(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def test_setup_with_defaults_and_no_phone_buttons(hass):
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**BASE, "menu": {}, "phone_buttons": {}}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["entities"] == ["light.desk"]
    assert result["options"]["phone_url"] == ""


async def test_phone_section_values_are_read_and_errors_show_at_the_top(hass):
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**BASE, "menu": {"state_wait": "5"}, "phone_buttons": {"phone_url": "not a url"}},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_phone_url"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            **BASE,
            "menu": {"state_wait": "5"},
            "phone_buttons": {"phone_url": "http://192.0.2.115", "phone_username": "admin", "phone_password": "pw"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["state_wait"] == "5"
    assert result["options"]["phone_url"] == "http://192.0.2.115"
    assert result["options"]["phone_username"] == "admin"


async def test_configure_keeps_the_login_and_phone_password(hass):
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**BASE, "menu": {}, "phone_buttons": {"phone_url": "http://192.0.2.115", "phone_username": "admin", "phone_password": "pw"}},
    )
    entry = result["result"]
    old_hash = entry.data["password_hash"]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "profile_name": "Desk phone",
            "base_url": "http://192.0.2.50:8123",
            "entities": ["light.desk", "light.hall"],
            "menu": {},
            "login": {},
            "phone_buttons": {"phone_url": "http://192.0.2.115", "phone_username": "admin"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["phone_password"] == "pw"
    assert entry.options["entities"] == ["light.desk", "light.hall"]
    assert entry.data["password_hash"] == old_hash
    assert entry.title == "Desk phone"
