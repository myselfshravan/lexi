"""Hub adapters: dry-run, webhook (HA adapter tests live below)."""
from unittest import mock

import pytest
import requests

import home_hub
from home_hub import HubError


def test_default_is_dry_run_and_keeps_v1_wording():
    hub = home_hub.make_hub()
    assert hub.kind == "dryrun"
    assert hub.control("garden", "light", "off") == "Done — turned off the garden light."
    assert hub.control("bedroom", "ac", "set", "22") == "Done — set the bedroom ac to 22."
    assert hub.scene("movie night") == "Running the movie night scene."


def test_url_without_type_means_webhook():
    assert home_hub.make_hub("", "http://x/cmd").kind == "webhook"


def test_webhook_posts_v1_payload_with_token():
    http = mock.Mock()
    hub = home_hub.make_hub("webhook", "http://x/cmd", "tok", session=http)
    assert hub.control("hall", "fan", "on") == "Done — turned on the hall fan."
    kw = http.post.call_args.kwargs
    assert kw["json"] == {"type": "control", "area": "hall", "device": "fan",
                          "action": "on", "value": None}
    assert kw["headers"]["Authorization"] == "Bearer tok"
    assert kw["timeout"] == home_hub.HUB_TIMEOUT


def test_webhook_failure_is_a_spoken_hub_error():
    http = mock.Mock()
    http.post.side_effect = requests.Timeout()
    hub = home_hub.make_hub("webhook", "http://x/cmd", session=http)
    with pytest.raises(HubError) as e:
        hub.scene("goodnight")
    assert e.value.speech == "I couldn't reach the home hub."


def test_bad_config_is_rejected():
    with pytest.raises(ValueError):
        home_hub.make_hub("webhook", "")
    with pytest.raises(ValueError):
        home_hub.make_hub("nope")


# --------------------------------------------------------------------------- #
#  Home Assistant adapter — HTTP mocked against the documented REST shapes     #
# --------------------------------------------------------------------------- #
import json  # noqa: E402

AREAS = [
    ["Living Room", ["light.living_room_ceiling", "light.living_room_lamp", "fan.living_room",
                     "media_player.living_room_tv", "cover.living_room_curtains"]],
    ["Master Bedroom", ["light.master_bedroom", "climate.master_bedroom_ac",
                        "cover.master_bedroom_blinds", "switch.master_bedroom_geyser",
                        "switch.master_bedroom_plug", "lock.master_bedroom_door"]],
    ["Garden", ["light.garden", "cover.main_gate", "cover.garden_shade"]],
]
STATES = [
    {"entity_id": "scene.movie_night", "attributes": {"friendly_name": "Movie Night"}},
    {"entity_id": "scene.good_morning", "attributes": {"friendly_name": "Good Morning"}},
    {"entity_id": "light.garden", "attributes": {"friendly_name": "Garden"}},
]


class FakeHA:
    """Records requests; answers /api/template, /api/states, /api/, services."""

    def __init__(self, fail=None, status=200):
        self.calls = []
        self.fail = fail
        self.status = status

    def request(self, method, url, json=None, headers=None, timeout=None):
        assert headers["Authorization"] == "Bearer ha_token"
        assert timeout == home_hub.HUB_TIMEOUT
        self.calls.append((method, url, json))
        if self.fail:
            raise self.fail
        r = mock.Mock(status_code=self.status)
        if url.endswith("/api/template"):
            r.text = _json.dumps(AREAS)
        elif url.endswith("/api/states"):
            r.json.return_value = STATES
        else:
            r.json.return_value = [{"message": "API running."}]
        return r

    def services(self):
        return [(u.split("/api/services/")[1], b) for m, u, b in self.calls
                if "/api/services/" in u]


_json = json


def ha(**kw):
    fake = FakeHA(**kw)
    return home_hub.make_hub("homeassistant", "http://ha.local:8123/api/", "ha_token",
                             session=fake), fake


def test_ha_url_is_normalised():
    hub, _ = ha()
    assert hub.base == "http://ha.local:8123"


def test_ha_needs_url_and_token():
    with pytest.raises(ValueError):
        home_hub.make_hub("homeassistant", "http://ha.local:8123", "")


@pytest.mark.parametrize("area,device,action,value,service,body", [
    ("living room", "lights", "on", None, "light/turn_on",
     {"entity_id": ["light.living_room_ceiling", "light.living_room_lamp"]}),
    ("the living room", "light", "off", None, "light/turn_off",
     {"entity_id": ["light.living_room_ceiling", "light.living_room_lamp"]}),
    ("living room", "lights", "toggle", None, "light/toggle",
     {"entity_id": ["light.living_room_ceiling", "light.living_room_lamp"]}),
    ("living room", "light", "set", "40 percent", "light/turn_on",
     {"entity_id": ["light.living_room_ceiling", "light.living_room_lamp"], "brightness_pct": 40}),
    ("living room", "fan", "set", "3", "fan/set_percentage",
     {"entity_id": ["fan.living_room"], "percentage": 60}),
    ("living room", "fan", "set", "75", "fan/set_percentage",
     {"entity_id": ["fan.living_room"], "percentage": 75}),
    ("living room", "fan", "on", None, "fan/turn_on", {"entity_id": ["fan.living_room"]}),
    ("master bedroom", "ac", "on", None, "climate/turn_on",
     {"entity_id": ["climate.master_bedroom_ac"]}),
    ("bedroom", "ac", "set", "22", "climate/set_temperature",
     {"entity_id": ["climate.master_bedroom_ac"], "temperature": 22.0}),
    ("master bedroom", "blinds", "close", None, "cover/close_cover",
     {"entity_id": ["cover.master_bedroom_blinds"]}),
    ("master bedroom", "curtain", "stop", None, "cover/stop_cover",
     {"entity_id": ["cover.master_bedroom_blinds"]}),
    ("living room", "curtains", "set", "50", "cover/set_cover_position",
     {"entity_id": ["cover.living_room_curtains"], "position": 50}),
    ("garden", "gate", "open", None, "cover/open_cover", {"entity_id": ["cover.main_gate"]}),
    ("garden", "curtains", "open", None, "cover/open_cover", {"entity_id": ["cover.garden_shade"]}),
    ("master bedroom", "geyser", "on", None, "switch/turn_on",
     {"entity_id": ["switch.master_bedroom_geyser"]}),
    ("master bedroom", "plug", "off", None, "switch/turn_off",
     {"entity_id": ["switch.master_bedroom_plug"]}),
    ("living room", "tv", "off", None, "media_player/turn_off",
     {"entity_id": ["media_player.living_room_tv"]}),
    ("all", "lights", "off", None, "light/turn_off",
     {"entity_id": ["light.garden", "light.living_room_ceiling", "light.living_room_lamp",
                    "light.master_bedroom"]}),
])
def test_ha_action_table(area, device, action, value, service, body):
    hub, fake = ha()
    speech = hub.control(area, device, action, value)
    assert fake.services() == [(service, body)]
    assert speech.startswith("Done — ")


def test_ha_spoken_confirmation_is_specific():
    hub, _ = ha()
    assert hub.control("living room", "lights", "on") == \
        "Done — turned on 2 lights in the Living Room."
    assert hub.control("bedroom", "ac", "set", "22") == \
        "Done — set the Master Bedroom ac to 22."
    assert hub.control("all", "lights", "off") == "Done — turned off 4 lights across the house."


def test_ha_area_map_is_cached():
    hub, fake = ha()
    hub.control("garden", "light", "on")
    hub.control("garden", "light", "off")
    assert sum(u.endswith("/api/template") for _, u, _ in fake.calls) == 1


def test_ha_unknown_room_and_missing_device_do_nothing():
    hub, fake = ha()
    with pytest.raises(HubError, match="couldn't find a room called attic"):
        hub.control("attic", "light", "on")
    with pytest.raises(HubError, match="couldn't find a fan in the Garden"):
        hub.control("garden", "fan", "on")
    assert fake.services() == []


def test_ha_unsupported_combos_do_nothing():
    hub, fake = ha()
    with pytest.raises(HubError, match="can't open a fan"):
        hub.control("living room", "fan", "open")
    with pytest.raises(HubError, match="only on or off"):
        hub.control("master bedroom", "plug", "set", "5")
    with pytest.raises(HubError, match="What should I set"):
        hub.control("living room", "light", "set", "bright")
    with pytest.raises(HubError, match="don't know how to control a toaster"):
        hub.control("living room", "toaster", "on")
    assert fake.services() == []


def test_ha_never_touches_locks_or_alarms():
    hub, fake = ha()
    assert "don't control locks" in hub.control("master bedroom", "door lock", "open")
    assert "don't control locks" in hub.control("all", "alarm", "off")
    assert fake.calls == []


def test_ha_scenes_fuzzy_match():
    hub, fake = ha()
    assert hub.scene("movie night") == "Running the Movie Night scene."
    assert hub.scene("the good morning scene") == "Running the Good Morning scene."
    assert fake.services() == [("scene/turn_on", {"entity_id": "scene.movie_night"}),
                               ("scene/turn_on", {"entity_id": "scene.good_morning"})]
    with pytest.raises(HubError, match="don't have a scene called party"):
        hub.scene("party")


def test_ha_down_is_spoken_truthfully():
    hub, _ = ha(fail=requests.ConnectionError("refused"))
    with pytest.raises(HubError) as e:
        hub.control("garden", "light", "on")
    assert e.value.speech == "I couldn't reach Home Assistant."


def test_ha_bad_token_is_spoken_truthfully():
    hub, _ = ha(status=401)
    with pytest.raises(HubError, match="rejected my access token"):
        hub.scene("movie night")


def test_ha_check_and_warm():
    hub, _ = ha()
    level, msg = hub.check()
    assert level == "PASS" and "3 areas" in msg and "2 scenes" in msg
    assert "ha_token" not in msg
    down, _ = ha(fail=requests.Timeout())
    assert down.check()[0] == "FAIL"
    down.warm()  # must not raise
