"""The XML pages the phone shows."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlencode

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .actions import _available_actions, _default_action_id, _selected_and_state, _short
from .const import (
    CHOICE_PAGE_SIZE,
    CONF_PROFILE_ID,
    DEFAULT_SHOW_CONTROLS_ENTRY,
    DEFAULT_TAP_BEHAVIOR,
    ENTITY_PAGE_SIZE,
    MAX_XML_BYTES,
    ROOT_PAGE_SIZE,
    TAP_BEHAVIOR_MENU,
)


def _url(endpoint_url: str, **query: Any) -> str:
    """Build an absolute URL for a given phone-profile endpoint."""
    return f"{endpoint_url.rstrip('/')}?{urlencode(query)}"




def _menu_state_label(state: Any) -> str:
    """Return a compact state summary that is more useful than raw state alone."""
    domain = state.entity_id.split(".", 1)[0]
    attrs = state.attributes
    current = str(state.state)

    if current in {"unknown", "unavailable", "none"}:
        return current.title()

    if domain in {"scene", "script", "button", "input_button"}:
        # Their state is when they last ran; the row's action runs them.
        return ""

    if domain == "light":
        if current == "on" and isinstance(attrs.get("brightness"), (int, float)):
            percent = round(float(attrs["brightness"]) * 100 / 255)
            return f"On · {percent}%"
        return "On" if current == "on" else "Off" if current == "off" else current

    if domain == "cover":
        position = attrs.get("current_position")
        if isinstance(position, (int, float)):
            return f"{current.title()} · {round(position)}%"

    if domain == "climate":
        target = attrs.get("temperature")
        unit = attrs.get("temperature_unit", "°")
        if isinstance(target, (int, float)):
            return f"{current.title()} · {target:g}{unit}"

    if domain == "media_player":
        title = attrs.get("media_title")
        if title and current in {"playing", "paused", "buffering"}:
            return f"{current.title()} · {_short(title, 28)}"

    if domain in {"sensor", "binary_sensor", "number", "input_number"}:
        unit = attrs.get("unit_of_measurement")
        if unit:
            return f"{current} {unit}"

    try:
        float(current)
    except ValueError:
        return current.replace("_", " ").capitalize()
    return current


def _xml_menu(
    title: str,
    items: list[tuple[str, str]],
    *,
    base_url: str,
    previous: str | None = None,
) -> str:
    """Render one Yealink TextMenu XML object."""
    root_attrs = {
        "style": "numbered",
        "Beep": "no",
        "Timeout": "60",
        "LockIn": "no",
    }
    if previous:
        root_attrs["previous"] = previous
    root = ET.Element("YealinkIPPhoneTextMenu", root_attrs)
    ET.SubElement(root, "Title", {"wrap": "yes"}).text = _short(title, 80)
    for prompt, uri in items[:29]:
        menu_item = ET.SubElement(root, "MenuItem")
        ET.SubElement(menu_item, "Prompt").text = _short(prompt, 85)
        ET.SubElement(menu_item, "URI").text = uri
    if not items:
        item = ET.SubElement(root, "MenuItem")
        ET.SubElement(item, "Prompt").text = "No items"
        ET.SubElement(item, "URI").text = _url(base_url, view="menu")
    xml = '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(
        root, encoding="unicode", short_empty_elements=True
    )
    encoded_len = len(xml.encode("utf-8"))
    if encoded_len > MAX_XML_BYTES:
        # Keep the phone within Yealink's documented XML size limit by reducing
        # an exceptionally large item list. Normal pages are capped below 30.
        return _xml_menu(
            _short(title, 50),
            [
                ("XML too large; open a smaller page", _url(base_url, view="menu")),
                ("Return to menu", _url(base_url, view="menu")),
            ],
            base_url=base_url,
            previous=previous,
        )
    return xml


def _domain_label(domain: str) -> str:
    """Return a phone-friendly domain label."""
    known = {
        "binary_sensor": "Binary sensors",
        "input_boolean": "Input booleans",
        "input_button": "Input buttons",
        "input_datetime": "Input date/time",
        "input_number": "Input numbers",
        "input_select": "Input selects",
        "input_text": "Input text",
        "media_player": "Media players",
        "person": "People",
        "sun": "Sun",
        "todo": "To-do lists",
        "water_heater": "Water heaters",
    }
    return known.get(domain, domain.replace("_", " ").title() + "s")


def _display_name(state: Any) -> str:
    """Get a display name from state attributes."""
    return str(state.attributes.get("friendly_name") or state.entity_id)


def _entity_rows(hass: HomeAssistant, selected: list[str]) -> list[Any]:
    """Return selected entities in the exact order chosen in the profile options."""
    states = []
    seen: set[str] = set()
    for entity_id in selected:
        if entity_id in seen:
            continue
        seen.add(entity_id)
        if (state := hass.states.get(entity_id)) is not None:
            states.append(state)
    return states


def _entity_uri(
    endpoint_url: str,
    entity_id: str,
    choice_page: int = 0,
    menu_page: int = 0,
) -> str:
    """Build the detail URL while preserving the user's position in the profile."""
    return _url(
        endpoint_url,
        view="entity",
        entity_id=entity_id,
        choice_page=choice_page,
        menu_page=menu_page,
    )


def _render_menu(
    hass: HomeAssistant,
    selected: list[str],
    page: int,
    endpoint_url: str,
    profile_name: str,
    *,
    tap_behavior: str = DEFAULT_TAP_BEHAVIOR,
    show_controls_entry: bool = DEFAULT_SHOW_CONTROLS_ENTRY,
    notice: str | None = None,
) -> str:
    """Render the ordered profile menu, optionally using one-tap actions.

    Page size is measured in entities. In direct-action mode, a second
    controls row may be shown for each entity; limiting the page to 12 entities
    keeps the resulting TextMenu under Yealink's item limit including refresh,
    navigation, and post-action notice rows.
    """
    rows = _entity_rows(hass, selected)
    split_rows = tap_behavior != TAP_BEHAVIOR_MENU and show_controls_entry
    # Reserve space for previous/next, refresh, and a post-action notice while
    # staying below Yealink's 29 clickable-menu-item limit.
    entity_page_size = 12 if split_rows else ROOT_PAGE_SIZE
    start = page * entity_page_size
    current = rows[start : start + entity_page_size]
    items: list[tuple[str, str]] = []
    if notice:
        items.append((f"Result: {_short(notice, 55)}", _url(endpoint_url, view="menu", page=page)))
    if page > 0:
        items.append(("← Previous page", _url(endpoint_url, view="menu", page=page - 1)))
    for state in current:
        entity_id = state.entity_id
        friendly = _short(_display_name(state), 51)
        state_text = _short(_menu_state_label(state), 28)
        default_action = _default_action_id(state, tap_behavior)
        if default_action:
            target = _url(
                endpoint_url,
                view="action",
                entity_id=entity_id,
                action=default_action,
                choice_page=0,
                menu_page=page,
            )
        else:
            target = _entity_uri(endpoint_url, entity_id, menu_page=page)
        items.append((f"{friendly} — {state_text}" if state_text else friendly, target))
        if split_rows and default_action:
            items.append((f"Controls: {friendly}", _entity_uri(endpoint_url, entity_id, menu_page=page)))
    if start + entity_page_size < len(rows):
        items.append(("Next page →", _url(endpoint_url, view="menu", page=page + 1)))
    if not rows:
        items.append(("No entities available", _url(endpoint_url, view="menu", page=page)))
    items.append(("↻ Refresh states", _url(endpoint_url, view="menu", page=page)))
    if not items:
        items.append(("No entities available", _url(endpoint_url, view="menu")))
    if len(items) > 29:
        # Final safety cap for unusually large pages or future extra rows.
        # Retain the useful entities first and leave room for pagination.
        items = items[:29]
    return _xml_menu(
        profile_name,
        items,
        base_url=endpoint_url,
        previous=_url(endpoint_url, view="menu", page=max(0, page - 1)),
    )


def _render_domain(hass: HomeAssistant, selected: list[str], domain: str, page: int, menu_page: int, base_url: str) -> str:
    """Render a paginated list of selected entities in one domain."""
    rows = [state for state in _entity_rows(hass, selected) if state.entity_id.split(".", 1)[0] == domain]
    start = page * ENTITY_PAGE_SIZE
    current = rows[start : start + ENTITY_PAGE_SIZE]
    items: list[tuple[str, str]] = []
    if page > 0:
        items.append(("← Previous entities", _url(base_url, view="domain", domain=domain, page=page - 1, menu_page=menu_page)))
    for state in current:
        friendly = _short(_display_name(state), 55)
        state_text = _short(state.state, 18)
        items.append((f"{friendly} — {state_text}", _entity_uri(base_url, state.entity_id)))
    if start + ENTITY_PAGE_SIZE < len(rows):
        items.append(("Next entities →", _url(base_url, view="domain", domain=domain, page=page + 1, menu_page=menu_page)))
    if not rows:
        items.append(("No selected entities in this category", _url(base_url, view="menu", page=menu_page)))
    return _xml_menu(_domain_label(domain), items, base_url=base_url, previous=_url(base_url, view="menu", page=menu_page))


def _render_entity(
    hass: HomeAssistant,
    selected: list[str],
    entity_id: str,
    choice_page: int = 0,
    *,
    base_url: str,
    menu_page: int = 0,
    notice: str | None = None,
) -> str:
    """Render entity status, available controls, and choice pagination."""
    state = _selected_and_state(hass, selected, entity_id)
    if state is None:
        return _xml_menu("Entity unavailable", [("Return to menu", _url(base_url, view="menu", page=menu_page))], base_url=base_url, previous=_url(base_url, view="menu", page=menu_page))

    actions = _available_actions(state)
    # Potentially long option lists must be paginated instead of being allowed
    # to crowd important controls off the T42S screen.
    choice_ids = [
        key
        for key in actions
        if key.startswith(("choose_", "hvac_mode_", "water_mode_"))
    ]
    choice_start = choice_page * CHOICE_PAGE_SIZE
    choice_id_set = set(choice_ids)
    base_actions = {
        key: action for key, action in actions.items() if key not in choice_id_set
    }

    items: list[tuple[str, str]] = []
    if notice:
        items.append((f"Last action: {_short(notice, 55)}", _entity_uri(base_url, entity_id, choice_page, menu_page)))
    items.append((f"State: {_short(state.state, 42)}", _entity_uri(base_url, entity_id, choice_page, menu_page)))
    for key in ("unit_of_measurement", "current_temperature", "temperature", "humidity", "battery_level", "percentage", "hvac_mode", "source", "friendly_name"):
        value = state.attributes.get(key)
        if value is None or key == "friendly_name":
            continue
        label = f"{key.replace('_', ' ').title()}: {_short(value, 46)}"
        items.append((label, _entity_uri(base_url, entity_id, choice_page, menu_page)))
        # Reserve display space for controls and both pagination directions.
        if len(items) >= 3:
            break

    # Keep basic controls on screen, then page through select/input_select choices.
    for action_id, action in base_actions.items():
        items.append((action["label"], _url(base_url, view="action", entity_id=entity_id, action=action_id, choice_page=choice_page, menu_page=menu_page)))
    for action_id in choice_ids[choice_start : choice_start + CHOICE_PAGE_SIZE]:
        items.append((actions[action_id]["label"], _url(base_url, view="action", entity_id=entity_id, action=action_id, choice_page=choice_page, menu_page=menu_page)))
    if choice_start > 0:
        items.append(("← Previous choices", _entity_uri(base_url, entity_id, choice_page - 1, menu_page)))
    if choice_start + CHOICE_PAGE_SIZE < len(choice_ids):
        items.append(("More choices →", _entity_uri(base_url, entity_id, choice_page + 1, menu_page)))

    return _xml_menu(_short(_display_name(state), 60), items, base_url=base_url, previous=_url(base_url, view="menu", page=menu_page))


def _error_xml(message: str, endpoint_url: str, profile_name: str = "Home Assistant") -> str:
    """Render an error in a phone-friendly XML menu."""
    return _xml_menu(
        profile_name,
        [(message, _url(endpoint_url, view="menu"))],
        base_url=endpoint_url,
        previous=_url(endpoint_url, view="menu"),
    )


def _entry_profile_id(entry: ConfigEntry) -> str:
    """Return a stable profile slug; old single-profile entries become default."""
    return str(entry.data.get(CONF_PROFILE_ID) or "default")
