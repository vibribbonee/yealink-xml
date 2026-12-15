"""Yealink XML Browser endpoints for Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .push import register_push_notification_service
from .views import YealinkXmlProfileView, YealinkXmlView

_LOGGER = logging.getLogger(__name__)


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register the HTTP route once; it reads active config-entry options per request."""
    hass.http.register_view(YealinkXmlView())
    hass.http.register_view(YealinkXmlProfileView())
    register_push_notification_service(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the integration config entry."""
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.BUTTON])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload phone action entities for this profile."""
    return await hass.config_entries.async_unload_platforms(entry, [Platform.BUTTON])


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload platforms when profile options or phone credentials change."""
    await hass.config_entries.async_reload(entry.entry_id)
