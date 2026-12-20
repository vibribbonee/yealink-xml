"""Menu rows read as words, and scenes show no timestamp."""
from homeassistant.core import State

from custom_components.yealink_xml.render import _menu_state_label


def test_scene_shows_no_timestamp():
    assert _menu_state_label(State("scene.movie_night", "2026-12-14T19:00:00+00:00")) == ""


def test_words_are_capitalised_and_numbers_kept():
    assert _menu_state_label(State("lock.front_door", "locked")) == "Locked"
    assert _menu_state_label(State("vacuum.robot", "returning_home")) == "Returning home"
    assert _menu_state_label(State("sensor.count", "3")) == "3"
    assert _menu_state_label(State("light.desk", "on", {"brightness": 128})) == "On · 50%"
