"""The HTTP endpoints the phone opens."""

from __future__ import annotations

import logging
from urllib.parse import quote

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.components.http.ban import process_success_login, process_wrong_login
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from .actions import (
    _available_actions,
    _configured_state_wait,
    _resolve_action_data,
    _selected_and_state,
    _should_wait_for_state_update,
    _state_snapshot,
    _wait_for_entity_update,
)
from .auth import _async_verify_basic_auth, _sign_xml_links, _verify_signed_request
from .const import (
    AFTER_ACTION_ENTITY,
    CONF_AFTER_ACTION,
    CONF_BASE_URL,
    CONF_ENTITIES,
    CONF_PROFILE_NAME,
    CONF_SHOW_CONTROLS_ENTRY,
    CONF_STATE_WAIT,
    CONF_TAP_BEHAVIOR,
    DEFAULT_AFTER_ACTION,
    DEFAULT_SHOW_CONTROLS_ENTRY,
    DEFAULT_STATE_WAIT,
    DEFAULT_TAP_BEHAVIOR,
    DOMAIN,
    VIEW_PATH,
)
from .render import (
    _entry_profile_id,
    _error_xml,
    _render_domain,
    _render_entity,
    _render_menu,
)

_LOGGER = logging.getLogger(__name__)


def _int_query(request: web.Request, key: str, default: int = 0) -> int:
    """Read a non-negative integer query parameter safely."""
    try:
        return max(0, int(request.query.get(key, default)))
    except (TypeError, ValueError):
        return default


class YealinkXmlView(HomeAssistantView):
    """Serve the legacy root endpoint and support ?profile=slug selection."""

    url = VIEW_PATH
    name = "api:yealink_xml"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        """Handle a profile request on the backwards-compatible endpoint."""
        return await self._handle(request, request.query.get("profile"))

    async def _handle(self, request: web.Request, requested_profile: str | None) -> web.Response:
        """Select a profile, authenticate it, and serve XML or an allowed action."""
        hass: HomeAssistant = request.app[KEY_HASS]
        # Only profiles that are set up: a disabled one must not serve menus or run actions.
        entries = [
            item for item in hass.config_entries.async_entries(DOMAIN)
            if item.state is ConfigEntryState.LOADED
        ]
        entry: ConfigEntry | None = None

        if requested_profile:
            entry = next((item for item in entries if _entry_profile_id(item) == requested_profile), None)
            if entry is None:
                return web.Response(status=404, text="Unknown Yealink phone profile")
        else:
            # Existing phone URLs without a profile keep working for legacy/default
            # profiles. Otherwise, a single configured profile is unambiguous.
            defaults = [item for item in entries if _entry_profile_id(item) == "default"]
            if len(defaults) == 1:
                entry = defaults[0]
            elif len(entries) == 1:
                entry = entries[0]
            elif not entries:
                return web.Response(status=404, text="Yealink XML Browser is not configured")
            else:
                return web.Response(
                    status=400,
                    text="Specify the phone profile in the URL, e.g. /api/yealink_xml/bedroom?view=menu",
                )

        if entry is None:
            return web.Response(status=404, text="Yealink XML Browser integration is not configured")
        # The initial XML URL is authenticated with Basic Auth. Some phone
        # firmware does not re-send that header on each MenuItem URI, so links
        # emitted by this integration also carry an HMAC bound to the full
        # request path/query. This cannot be changed to another entity/action.
        # The signed-link check is cheap, so try it before the password hash.
        if not _verify_signed_request(request, entry):
            if not await _async_verify_basic_auth(hass, request, entry):
                if "Authorization" in request.headers:
                    # A wrong password, not a phone asking which login to send: Home Assistant
                    # notifies about it and, with ip_ban_enabled, bans the address after repeats.
                    await process_wrong_login(request)
                return web.Response(
                    status=401,
                    text="XML Browser authentication required",
                    headers={"WWW-Authenticate": 'Basic realm="Yealink XML Browser", charset="UTF-8"'},
                )
            process_success_login(request)

        selected = list(entry.options.get(CONF_ENTITIES, []))
        origin_url = str(entry.options.get(CONF_BASE_URL, "http://homeassistant.local:8123")).rstrip("/")
        profile_id = _entry_profile_id(entry)
        # Menus always link back to this profile-specific path. A room's phone can
        # therefore never accidentally land in another room's allowlist.
        endpoint_url = f"{origin_url}{VIEW_PATH}/{quote(profile_id, safe='')}"
        profile_name = str(entry.options.get(CONF_PROFILE_NAME, entry.title or profile_id))
        view = request.query.get("view", "menu")
        page = _int_query(request, "page")
        menu_page = _int_query(request, "menu_page")
        choice_page = _int_query(request, "choice_page")

        try:
            tap_behavior = str(entry.options.get(CONF_TAP_BEHAVIOR, DEFAULT_TAP_BEHAVIOR))
            after_action = str(entry.options.get(CONF_AFTER_ACTION, DEFAULT_AFTER_ACTION))
            show_controls_entry = bool(entry.options.get(CONF_SHOW_CONTROLS_ENTRY, DEFAULT_SHOW_CONTROLS_ENTRY))

            if view == "menu":
                xml = _render_menu(
                    hass,
                    selected,
                    page,
                    endpoint_url,
                    profile_name,
                    tap_behavior=tap_behavior,
                    show_controls_entry=show_controls_entry,
                )
            elif view == "domain":
                # Legacy category URLs remain navigable after the upgrade.
                domain = request.query.get("domain", "")
                if not domain or "." in domain or not domain.replace("_", "").isalnum():
                    xml = _error_xml("Invalid category", endpoint_url, profile_name)
                else:
                    xml = _render_domain(hass, selected, domain, page, menu_page, endpoint_url)
            elif view == "entity":
                entity_id = request.query.get("entity_id", "")
                if _selected_and_state(hass, selected, entity_id) is None:
                    xml = _error_xml("Entity is not selected or unavailable", endpoint_url, profile_name)
                else:
                    xml = _render_entity(
                        hass, selected, entity_id, choice_page,
                        base_url=endpoint_url, menu_page=menu_page,
                    )
            elif view == "action":
                entity_id = request.query.get("entity_id", "")
                action_id = request.query.get("action", "")
                state = _selected_and_state(hass, selected, entity_id)
                if state is None:
                    xml = _error_xml("Entity is not selected or unavailable", endpoint_url, profile_name)
                else:
                    action = _available_actions(state).get(action_id)
                    if action is None:
                        xml = _error_xml("Action is not allowed for this entity", endpoint_url, profile_name)
                    else:
                        service_data = {"entity_id": entity_id, **_resolve_action_data(state, action)}
                        previous_snapshot = _state_snapshot(state)
                        try:
                            await hass.services.async_call(
                                action["domain"],
                                action["service"],
                                service_data,
                                blocking=True,
                            )
                            # Service completion doesn't always mean the entity has
                            # published its new state yet (especially for slower LAN
                            # or cloud devices). Wait only when the selected entity is
                            # expected to change, and return immediately on an update.
                            state_wait = _configured_state_wait(
                                entry.options.get(CONF_STATE_WAIT, DEFAULT_STATE_WAIT)
                            )
                            if state_wait and _should_wait_for_state_update(state, action_id):
                                updated = await _wait_for_entity_update(
                                    hass, entity_id, previous_snapshot, state_wait
                                )
                                if not updated:
                                    _LOGGER.debug(
                                        "Timed out waiting %.1fs for %s to report after %s",
                                        state_wait,
                                        entity_id,
                                        action_id,
                                    )
                            if after_action == AFTER_ACTION_ENTITY:
                                xml = _render_entity(
                                    hass,
                                    selected,
                                    entity_id,
                                    choice_page,
                                    base_url=endpoint_url,
                                    menu_page=menu_page,
                                    notice=action["label"],
                                )
                            else:
                                xml = _render_menu(
                                    hass,
                                    selected,
                                    menu_page,
                                    endpoint_url,
                                    profile_name,
                                    tap_behavior=tap_behavior,
                                    show_controls_entry=show_controls_entry,
                                )
                        except Exception:  # noqa: BLE001 - show failure on the phone
                            _LOGGER.exception("Yealink action failed for %s (%s)", entity_id, action_id)
                            if after_action == AFTER_ACTION_ENTITY:
                                xml = _render_entity(
                                    hass,
                                    selected,
                                    entity_id,
                                    choice_page,
                                    base_url=endpoint_url,
                                    menu_page=menu_page,
                                    notice="Action failed; check Home Assistant logs",
                                )
                            else:
                                xml = _render_menu(
                                    hass,
                                    selected,
                                    menu_page,
                                    endpoint_url,
                                    profile_name,
                                    tap_behavior=tap_behavior,
                                    show_controls_entry=show_controls_entry,
                                    notice="Action failed; check Home Assistant logs",
                                )
            else:
                xml = _error_xml("Unknown menu request", endpoint_url, profile_name)
        except Exception:  # noqa: BLE001 - don't return tracebacks to the phone
            _LOGGER.exception("Could not build Yealink XML response for profile %s", profile_id)
            xml = _error_xml("Could not build menu; check Home Assistant logs", endpoint_url, profile_name)

        # Sign all child links after rendering. The initial URL still requires
        # Basic Auth; follow-up requests can safely work on phones that do not
        # resend Authorization for URI links.
        xml = _sign_xml_links(xml, entry)
        return web.Response(
            text=xml,
            content_type="text/xml",
            charset="UTF-8",
            headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
        )


class YealinkXmlProfileView(YealinkXmlView):
    """Serve /api/yealink_xml/{profile} so each phone has a dedicated URL."""

    url = f"{VIEW_PATH}/{{profile}}"
    name = "api:yealink_xml:profile"

    async def get(self, request: web.Request, profile: str) -> web.Response:
        """Handle a request for the profile embedded in the URL path."""
        return await self._handle(request, profile)
