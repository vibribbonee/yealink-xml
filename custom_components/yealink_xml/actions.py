"""What a tap on an entity can do, and waiting for its new state."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.media_player.const import MediaPlayerEntityFeature
from homeassistant.core import HomeAssistant

from .const import (
    DEFAULT_STATE_WAIT,
    TAP_BEHAVIOR_MENU,
    TAP_BEHAVIOR_TOGGLE,
)


def _short(value: Any, limit: int = 75) -> str:
    """Make values safe and legible on small phone displays."""
    text = " ".join(str(value).replace("\x00", "").split())
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text

def _state_snapshot(state: Any | None) -> tuple[str, dict[str, Any]] | None:
    """Capture visible state and attributes so attribute-only updates count too."""
    if state is None:
        return None
    return state.state, dict(state.attributes)


def _should_wait_for_state_update(state: Any, action_id: str) -> bool:
    """Skip waiting for trigger-style actions that don't update their own entity."""
    domain = state.entity_id.split(".", 1)[0]

    # These actions affect other entities or have no reliable persistent state
    # on the selected entity itself.
    if (domain == "scene" and action_id == "activate") or (
        domain == "automation" and action_id == "automation_trigger"
    ):
        return False
    if domain == "script" and action_id == "run":
        return False
    if domain in {"button", "input_button"} and action_id == "press":
        return False

    # An idempotent request already matching the reported state cannot produce a
    # useful state transition; don't make the user wait for an update that won't come.
    if action_id in {"turn_on", "automation_enable", "media_on", "water_on"} and state.state == "on":
        return False
    if action_id in {"turn_off", "automation_disable", "media_off", "water_off"} and state.state == "off":
        return False
    if action_id == "open" and state.state in {"open", "opening"}:
        return False
    if action_id == "close" and state.state in {"closed", "closing"}:
        return False
    if action_id == "lock" and state.state in {"locked", "locking"}:
        return False
    if action_id == "unlock" and state.state in {"unlocked", "unlocking"}:
        return False
    return True


async def _wait_for_entity_update(
    hass: HomeAssistant,
    entity_id: str,
    previous_snapshot: tuple[str, dict[str, Any]] | None,
    timeout: float,
) -> bool:
    """Wait briefly for a service's state update before rendering the next menu.

    Returns early as soon as state or attributes change. If a device is slow or
    doesn't report a change, it stops at the configured timeout so the phone
    doesn't wait indefinitely.
    """
    if timeout <= 0:
        return False
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        current_snapshot = _state_snapshot(hass.states.get(entity_id))
        if current_snapshot is not None and current_snapshot != previous_snapshot:
            return True
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(0.1, remaining))


def _configured_state_wait(value: Any) -> float:
    """Read the configured max state-refresh wait, bounded to a safe range."""
    try:
        return min(5.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return float(DEFAULT_STATE_WAIT)


def _available_actions(state: Any) -> dict[str, dict[str, Any]]:
    """Build a strict allowlist of actions available for the current entity state."""
    entity_id = state.entity_id
    domain = entity_id.split(".", 1)[0]
    attrs = state.attributes
    result: dict[str, dict[str, Any]] = {}

    def add(
        action_id: str,
        label: str,
        service: str,
        extra: dict[str, Any] | None = None,
        service_domain: str | None = None,
    ) -> None:
        result[action_id] = {
            "label": label,
            "domain": service_domain or domain,
            "service": service,
            "data": extra or {},
        }

    if domain in {"light", "switch", "input_boolean", "fan", "humidifier", "siren", "remote"}:
        add("turn_on", "Turn on", "turn_on")
        add("turn_off", "Turn off", "turn_off")
        add("toggle", "Toggle", "toggle")

    if domain == "light" and state.state == "on":
        add("brightness_down", "Dim 20%", "turn_on", {"_brightness_delta": -51})
        add("brightness_up", "Brighten 20%", "turn_on", {"_brightness_delta": 51})

    if domain == "fan":
        percentage = attrs.get("percentage")
        try:
            percentage = int(percentage)
        except (TypeError, ValueError):
            percentage = None
        if percentage is not None:
            add("speed_down", "Fan speed −20%", "set_percentage", {"_percentage_delta": -20})
            add("speed_up", "Fan speed +20%", "set_percentage", {"_percentage_delta": 20})
        preset_modes = attrs.get("preset_modes", [])
        if isinstance(preset_modes, list):
            for index, mode in enumerate(preset_modes[:12]):
                add(f"choose_fan_preset_{index}", f"Preset: {_short(mode, 42)}", "set_preset_mode", {"preset_mode": mode})

    if domain == "automation":
        add("automation_enable", "Enable automation", "turn_on")
        add("automation_disable", "Disable automation", "turn_off")
        add("automation_trigger", "Run automation now", "trigger")
    elif domain in {"scene"}:
        add("activate", "Activate scene", "turn_on")
    elif domain == "script":
        add("run", "Run script", "turn_on")
        add("stop", "Stop script", "turn_off")
    elif domain == "button":
        add("press", "Press button", "press")
    elif domain == "input_button":
        add("press", "Press input button", "press")
    elif domain == "cover":
        add("open", "Open", "open_cover")
        add("stop", "Stop", "stop_cover")
        add("close", "Close", "close_cover")
        position = attrs.get("current_position")
        if isinstance(position, (int, float)):
            add("position_down", "Close by 20%", "set_cover_position", {"_position_delta": -20})
            add("position_up", "Open by 20%", "set_cover_position", {"_position_delta": 20})
    elif domain == "valve":
        add("open", "Open valve", "open_valve")
        add("stop", "Stop valve", "stop_valve")
        add("close", "Close valve", "close_valve")
    elif domain == "lock":
        add("lock", "Lock", "lock")
        add("unlock", "Unlock", "unlock")
    elif domain == "climate":
        modes = attrs.get("hvac_modes", [])
        if isinstance(modes, list):
            for index, mode in enumerate(modes[:12]):
                add(f"hvac_mode_{index}", f"Mode: {mode}", "set_hvac_mode", {"hvac_mode": mode})
        target = attrs.get("temperature")
        if isinstance(target, (float, int)) and not isinstance(target, bool):
            step = attrs.get("target_temp_step", 1)
            try:
                step = float(step)
            except (TypeError, ValueError):
                step = 1.0
            minimum = attrs.get("min_temp", target - 10)
            maximum = attrs.get("max_temp", target + 10)
            try:
                minimum, maximum = float(minimum), float(maximum)
            except (TypeError, ValueError):
                minimum, maximum = target - 10, target + 10
            add("temp_down", f"Temperature −{step:g}°", "set_temperature", {"_temperature_delta": -step})
            add("temp_up", f"Temperature +{step:g}°", "set_temperature", {"_temperature_delta": step})
            add("climate_off", "HVAC off", "set_hvac_mode", {"hvac_mode": "off"})
        for attr_name, action_prefix, service_name, label_prefix, data_key in (
            ("fan_modes", "choose_climate_fan_", "set_fan_mode", "Fan", "fan_mode"),
            ("preset_modes", "choose_climate_preset_", "set_preset_mode", "Preset", "preset_mode"),
            ("swing_modes", "choose_climate_swing_", "set_swing_mode", "Swing", "swing_mode"),
        ):
            modes = attrs.get(attr_name, [])
            if isinstance(modes, list):
                for index, mode in enumerate(modes[:12]):
                    add(f"{action_prefix}{index}", f"{label_prefix}: {_short(mode, 42)}", service_name, {data_key: mode})

    elif domain == "humidifier":
        target = attrs.get("humidity")
        if isinstance(target, (int, float)):
            add("humidity_down", "Humidity −5%", "set_humidity", {"_humidity_delta": -5})
            add("humidity_up", "Humidity +5%", "set_humidity", {"_humidity_delta": 5})

    elif domain == "media_player":
        # When Home Assistant publishes supported_features, only display
        # actions that the player advertises. Older integrations that omit the
        # field retain the compatibility fallback.
        try:
            features = int(attrs["supported_features"]) if "supported_features" in attrs else None
        except (TypeError, ValueError):
            features = None
        play_flag = int(MediaPlayerEntityFeature.PLAY)
        pause_flag = int(MediaPlayerEntityFeature.PAUSE)
        if features is None:
            add("play_pause", "Play / pause", "media_play_pause")
            add("next_track", "Next track", "media_next_track")
            add("previous_track", "Previous track", "media_previous_track")
            add("volume_down", "Volume down", "volume_down")
            add("volume_up", "Volume up", "volume_up")
            add("media_on", "Turn on", "turn_on")
            add("media_off", "Turn off", "turn_off")
        else:
            if features & play_flag and features & pause_flag:
                add("play_pause", "Play / pause", "media_play_pause")
            elif features & play_flag:
                add("media_play", "Play / resume", "media_play")
            elif features & pause_flag:
                add("media_pause", "Pause", "media_pause")
            if features & int(MediaPlayerEntityFeature.NEXT_TRACK):
                add("next_track", "Next track", "media_next_track")
            if features & int(MediaPlayerEntityFeature.PREVIOUS_TRACK):
                add("previous_track", "Previous track", "media_previous_track")
            if features & int(MediaPlayerEntityFeature.VOLUME_SET | MediaPlayerEntityFeature.VOLUME_STEP):
                add("volume_down", "Volume down", "volume_down")
                add("volume_up", "Volume up", "volume_up")
            if features & int(MediaPlayerEntityFeature.VOLUME_MUTE) and attrs.get("is_volume_muted") is not None:
                add("volume_mute", "Unmute" if attrs.get("is_volume_muted") else "Mute", "volume_mute", {"is_volume_muted": not bool(attrs.get("is_volume_muted"))})
            if features & int(MediaPlayerEntityFeature.TURN_ON):
                add("media_on", "Turn on", "turn_on")
            if features & int(MediaPlayerEntityFeature.TURN_OFF):
                add("media_off", "Turn off", "turn_off")
            if features & int(MediaPlayerEntityFeature.SHUFFLE_SET) and attrs.get("shuffle") is not None:
                add("shuffle_toggle", "Turn shuffle off" if attrs.get("shuffle") else "Turn shuffle on", "shuffle_set", {"shuffle": not bool(attrs.get("shuffle"))})
            if features & int(MediaPlayerEntityFeature.REPEAT_SET):
                for index, mode in enumerate(("off", "one", "all")):
                    add(f"choose_repeat_{index}", f"Repeat: {mode.title()}", "repeat_set", {"repeat": mode})
            if features & int(MediaPlayerEntityFeature.SELECT_SOUND_MODE):
                sound_modes = attrs.get("sound_mode_list", [])
                if isinstance(sound_modes, list):
                    for index, mode in enumerate(sound_modes[:12]):
                        add(f"choose_sound_mode_{index}", f"Sound: {_short(mode, 42)}", "select_sound_mode", {"sound_mode": mode})
        sources = attrs.get("source_list", [])
        if isinstance(sources, list) and (
            features is None or features & int(MediaPlayerEntityFeature.SELECT_SOURCE)
        ):
            for index, source in enumerate(sources[:24]):
                add(f"choose_source_{index}", f"Source: {_short(source, 42)}", "select_source", {"source": source})

    elif domain in {"select", "input_select"}:
        options = attrs.get("options", [])
        if isinstance(options, list):
            service = "select_option"
            for index, option in enumerate(options):
                add(f"choose_{index}", f"Select: {_short(option, 48)}", service, {"option": option})

    elif domain in {"number", "input_number"}:
        try:
            current = float(state.state)
            step = float(attrs.get("step", 1))
            minimum = float(attrs.get("min", current - 1000000))
            maximum = float(attrs.get("max", current + 1000000))
            service = "set_value"
            add("value_down", f"Decrease by {step:g}", service, {"_value_delta": -step})
            add("value_up", f"Increase by {step:g}", service, {"_value_delta": step})
            add("value_min", "Set minimum", service, {"value": minimum})
            add("value_max", "Set maximum", service, {"value": maximum})
        except (TypeError, ValueError):
            pass
    elif domain == "counter":
        add("increment", "Increment", "increment")
        add("decrement", "Decrement", "decrement")
        add("reset", "Reset", "reset")
    elif domain == "timer":
        add("timer_start", "Start timer", "start")
        add("timer_pause", "Pause timer", "pause")
        add("timer_cancel", "Cancel timer", "cancel")
        add("timer_finish", "Finish timer", "finish")
    elif domain == "vacuum":
        add("vacuum_start", "Start cleaning", "start")
        add("vacuum_pause", "Pause", "pause")
        add("vacuum_stop", "Stop", "stop")
        add("vacuum_home", "Return to base", "return_to_base")
        add("vacuum_spot", "Spot clean", "clean_spot")
    elif domain == "water_heater":
        add("water_on", "Turn on", "turn_on")
        add("water_off", "Turn off", "turn_off")
        modes = attrs.get("operation_list", [])
        if isinstance(modes, list):
            for index, mode in enumerate(modes[:12]):
                add(f"water_mode_{index}", f"Mode: {mode}", "set_operation_mode", {"operation_mode": mode})
    elif domain == "lawn_mower":
        add("mower_start", "Start mowing", "start_mowing")
        add("mower_pause", "Pause mowing", "pause")
        add("mower_dock", "Return to dock", "dock")
    elif domain == "input_datetime":
        # Input requires a separate phone input-screen workflow; report value only.
        pass

    # All other entity domains remain visible as read-only status items.
    return result


def _resolve_action_data(state: Any, action: dict[str, Any]) -> dict[str, Any]:
    """Resolve relative controls against the live state at click time.

    The action URL can remain open on the phone for a while. Computing +/-
    values when rendering it makes repeated presses use stale values, so these
    relative actions are calculated immediately before the service call.
    """
    data = dict(action["data"])
    attrs = state.attributes

    if "_brightness_delta" in data:
        current = attrs.get("brightness", 128)
        try:
            current = int(current)
        except (TypeError, ValueError):
            current = 128
        data["brightness"] = min(255, max(1, current + int(data.pop("_brightness_delta"))))

    if "_percentage_delta" in data:
        try:
            current = int(attrs.get("percentage", 0))
        except (TypeError, ValueError):
            current = 0
        data["percentage"] = min(100, max(0, current + int(data.pop("_percentage_delta"))))

    if "_temperature_delta" in data:
        try:
            current = float(attrs.get("temperature"))
            minimum = float(attrs.get("min_temp", current - 10))
            maximum = float(attrs.get("max_temp", current + 10))
            delta = float(data.pop("_temperature_delta"))
            data["temperature"] = min(maximum, max(minimum, current + delta))
        except (TypeError, ValueError):
            data.pop("_temperature_delta", None)

    if "_value_delta" in data:
        try:
            current = float(state.state)
            minimum = float(attrs.get("min", current - 1_000_000))
            maximum = float(attrs.get("max", current + 1_000_000))
            delta = float(data.pop("_value_delta"))
            data["value"] = min(maximum, max(minimum, current + delta if delta else current))
        except (TypeError, ValueError):
            data.pop("_value_delta", None)

    if "_position_delta" in data:
        try:
            current = float(attrs.get("current_position"))
            delta = float(data.pop("_position_delta"))
            data["position"] = min(100, max(0, current + delta))
        except (TypeError, ValueError):
            data.pop("_position_delta", None)

    if "_humidity_delta" in data:
        try:
            current = float(attrs.get("humidity"))
            delta = float(data.pop("_humidity_delta"))
            minimum = float(attrs.get("min_humidity", 0))
            maximum = float(attrs.get("max_humidity", 100))
            data["humidity"] = min(maximum, max(minimum, current + delta))
        except (TypeError, ValueError):
            data.pop("_humidity_delta", None)

    return data


def _default_action_id(state: Any, tap_behavior: str) -> str | None:
    """Return the one-tap action for an entity, or None to open its controls.

    The default-action mapping is intentionally conservative. In particular,
    locks and climate entities open their controls instead of performing a
    potentially surprising/security-sensitive action on a single key press.
    """
    actions = _available_actions(state)
    if tap_behavior == TAP_BEHAVIOR_MENU:
        return None
    if tap_behavior == TAP_BEHAVIOR_TOGGLE:
        return "toggle" if "toggle" in actions else None

    domain = state.entity_id.split(".", 1)[0]
    direct_actions = {
        "light": "toggle",
        "switch": "toggle",
        "input_boolean": "toggle",
        "fan": "toggle",
        "humidifier": "toggle",
        "siren": "toggle",
        "remote": "toggle",
        "automation": "automation_trigger",
        "scene": "activate",
        "script": "run",
        "button": "press",
        "input_button": "press",
    }
    if domain == "media_player":
        if "play_pause" in actions:
            return "play_pause"
        if state.state == "playing" and "media_pause" in actions:
            return "media_pause"
        if state.state in {"paused", "idle", "off", "standby", "on"} and "media_play" in actions:
            return "media_play"
        return None
    if domain in {"cover", "valve"}:
        # A direct press reverses a settled state. While a cover is moving,
        # Stop is the safest and most predictable one-press action.
        if state.state in {"opening", "closing"}:
            return "stop" if "stop" in actions else None
        if state.state == "closed":
            return "open" if "open" in actions else None
        if state.state == "open":
            return "close" if "close" in actions else None
        return None
    action_id = direct_actions.get(domain)
    return action_id if action_id in actions else None


def _selected_and_state(hass: HomeAssistant, selected: list[str] | set[str], entity_id: str) -> Any | None:
    """Resolve an entity only if it is on the configured allowlist."""
    if entity_id not in selected:
        return None
    return hass.states.get(entity_id)
