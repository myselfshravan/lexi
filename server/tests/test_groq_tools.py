"""The single Groq round-trip, tool dispatch and truthful error speech."""
import json
from unittest import mock

import pytest
import requests

import conftest


def groq_reply(content=None, tool_calls=None, status=200):
    r = mock.Mock(status_code=status, text="err")
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    r.json.return_value = {"choices": [{"message": msg}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    if status != 200:
        r.raise_for_status.side_effect = requests.HTTPError(str(status))
    return r


def call(name, args):
    raw = args if isinstance(args, str) else json.dumps(args)
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": raw}}


@pytest.fixture
def app(load_app):
    return load_app(GROQ_API_KEY="gsk_test", ALEXA_SKILL_ID=conftest.TEST_SKILL_ID)


def ask(app, reply, question="hi"):
    with mock.patch.object(app.requests, "post", return_value=reply) as post:
        with app.app.test_request_context("/"):
            out = app.ask_groq(question, [])
    return out, post


def test_plain_answer_is_spoken(app):
    out, post = ask(app, groq_reply("Rayleigh scattering, mostly."))
    assert out == "Rayleigh scattering, mostly."
    assert post.call_args.kwargs["timeout"] == 5


def test_tool_call_dispatches_and_speaks_confirmation(app):
    out, _ = ask(app, groq_reply(tool_calls=[call(
        "control_home", {"area": "living room", "device": "light", "action": "on"})]))
    assert out == "Done — turned on the living room light."


def test_malformed_tool_args_get_a_friendly_line(app):
    out, _ = ask(app, groq_reply(tool_calls=[call("control_home", "{not json")]))
    assert "didn't catch the details" in out


def test_missing_tool_args_get_a_friendly_line(app):
    out, _ = ask(app, groq_reply(tool_calls=[call("control_home", {"device": "light"})]))
    assert "which device" in out


def test_hub_down_is_reported_truthfully(load_app):
    app = load_app(GROQ_API_KEY="gsk_test", ALEXA_SKILL_ID=conftest.TEST_SKILL_ID,
                   HOME_HUB_URL="http://hub.invalid/cmd")
    assert app.hub.kind == "webhook"
    reply = groq_reply(tool_calls=[call(
        "run_scene", {"scene": "movie night"})])

    def fake_post(url, **kw):
        if "groq" in url:
            return reply
        raise requests.ConnectionError("down")

    with mock.patch("requests.post", side_effect=fake_post):
        with app.app.test_request_context("/"):
            out = app.ask_groq("movie time", [])
    assert out == "I couldn't reach the home hub."


def test_groq_http_error_raises_for_handler(app):
    with pytest.raises(requests.HTTPError):
        ask(app, groq_reply(status=500))


def test_unknown_hub_type_fails_at_boot(load_app):
    with pytest.raises(SystemExit, match="HOME_HUB_TYPE"):
        load_app(HOME_HUB_TYPE="zigbee2000")


def test_end_to_end_tool_call_reaches_home_assistant(load_app):
    from test_home_hub import FakeHA
    app = load_app(GROQ_API_KEY="gsk_test", ALEXA_SKILL_ID=conftest.TEST_SKILL_ID,
                   HOME_HUB_TYPE="homeassistant", HOME_HUB_URL="http://ha.local:8123",
                   HOME_HUB_TOKEN="ha_token")
    fake = FakeHA()
    app.hub.http = fake
    reply = groq_reply(tool_calls=[call(
        "control_home", {"area": "garden", "device": "gate", "action": "open"})])
    with mock.patch.object(app.requests, "post", return_value=reply):
        with app.app.test_request_context("/"):
            out = app.ask_groq("open the gate", [])
    assert out == "Done — opened the Garden gate."
    assert fake.services() == [("cover/open_cover", {"entity_id": ["cover.main_gate"]})]
    assert app.app.test_client().get("/health").get_json()["hub"] == "homeassistant"
