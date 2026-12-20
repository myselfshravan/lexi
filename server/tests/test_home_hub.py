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
