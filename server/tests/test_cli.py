"""lexi_cli: simulator (say/chat) over a mocked Groq, and doctor."""
import json
from unittest import mock

import requests

import conftest
from test_groq_tools import call, groq_reply

SECRETS = ("gsk_super_secret", "ha_super_secret")


def test_say_runs_the_real_skill(load_app, tmp_path):
    app = load_app(GROQ_API_KEY="gsk_test")  # no skill id needed for the CLI
    import lexi_cli
    lines = []
    with mock.patch.object(app.requests, "post", return_value=groq_reply("Hello there.")):
        code = lexi_cli.run_say("say hi", out=lines.append)
    assert code == 0 and lines == ["Hello there."]
    turns = [json.loads(l) for l in open(app.TURNS_LOG)]
    assert turns[-1]["source"] == "cli" and turns[-1]["query"] == "say hi"


def test_say_with_enforced_skill_id(load_app):
    app = load_app(GROQ_API_KEY="gsk_test", ALEXA_SKILL_ID=conftest.TEST_SKILL_ID)
    import lexi_cli
    lines = []
    reply = groq_reply(tool_calls=[call("run_scene", {"scene": "movie night"})])
    with mock.patch.object(app.requests, "post", return_value=reply):
        lexi_cli.run_say("movie time", out=lines.append)
    assert lines == ["Running the movie night scene."]


def test_chat_keeps_history_between_turns(load_app):
    app = load_app(GROQ_API_KEY="gsk_test")
    import lexi_cli
    replies = iter([groq_reply("Paris."), groq_reply("About two million people.")])
    seen = []

    def fake_post(url, json=None, **kw):
        seen.append(json["messages"])
        return next(replies)

    inputs = iter(["capital of france?", "how many people live there?", "bye"])
    lines = []
    with mock.patch.object(app.requests, "post", side_effect=fake_post):
        code = lexi_cli.run_chat(inp=lambda _: next(inputs), out=lines.append)
    assert code == 0
    assert lines[0].startswith("lexi › Hey, Lexi here")
    assert "lexi › Paris." in lines and "lexi › Catch you later." in lines
    second = seen[1]
    assert {"role": "assistant", "content": "Paris."} in second


def test_say_without_groq_key_explains(load_app):
    load_app()
    import lexi_cli
    lines = []
    lexi_cli.run_say("hello", out=lines.append)
    assert "Groq key isn't set" in lines[0]


def run_doctor(env, http):
    import lexi_cli
    lines = []
    code = lexi_cli.doctor(env=env, http=http, out=lines.append)
    return code, "\n".join(lines)


def test_doctor_empty_env_fails_clearly():
    http = mock.Mock()
    code, text = run_doctor({}, http)
    assert code == 1
    assert "FAIL  GROQ_API_KEY is not set" in text
    assert "FAIL  ALEXA_SKILL_ID is not set" in text
    assert "dry-run" in text and "NOT READY" in text
    http.get.assert_not_called()


def test_doctor_all_green_never_prints_secrets():
    from test_home_hub import FakeHA

    def get(url, headers=None, timeout=None):
        r = mock.Mock(status_code=200)
        if "groq" in url:
            assert headers["Authorization"] == "Bearer gsk_super_secret"
            r.json.return_value = {"data": [{"id": "openai/gpt-oss-120b"}]}
        else:
            r.json.return_value = {"status": "ok", "skill_id_set": True, "hub": "homeassistant"}
        return r

    fake = FakeHA()
    fake.get = get
    # FakeHA checks the token value; use the one it expects.
    env = {"GROQ_API_KEY": "gsk_super_secret", "ALEXA_SKILL_ID": conftest.TEST_SKILL_ID,
           "HOME_HUB_TYPE": "homeassistant", "HOME_HUB_URL": "http://ha.local:8123",
           "HOME_HUB_TOKEN": "ha_token", "LEXI_PUBLIC_URL": "https://lexi.example.com/"}
    code, text = run_doctor(env, fake)
    assert code == 0, text
    assert "READY — " in text and "FAIL" not in text
    assert "3 areas" in text and "https://lexi.example.com is live" in text
    for s in SECRETS + ("ha_token", conftest.TEST_SKILL_ID):
        assert s not in text


def test_doctor_reports_dead_tunnel_and_bad_key():
    http = mock.Mock()

    def get(url, **kw):
        if "groq" in url:
            return mock.Mock(status_code=401)
        raise requests.ConnectionError()

    http.get.side_effect = get
    code, text = run_doctor({"GROQ_API_KEY": "gsk_super_secret",
                             "ALEXA_SKILL_ID": "wrong",
                             "LEXI_PUBLIC_URL": "https://lexi.example.com"}, http)
    assert code == 1
    assert "Groq rejected GROQ_API_KEY" in text
    assert "doesn't look like amzn1.ask.skill" in text
    assert "is the backend running and the tunnel up" in text
    assert "gsk_super_secret" not in text


def test_main_parses_commands():
    import lexi_cli
    with mock.patch.object(lexi_cli, "load_env"), \
            mock.patch.object(lexi_cli, "run_say", return_value=0) as say:
        assert lexi_cli.main(["say", "turn", "on", "the", "fan"]) == 0
    say.assert_called_once_with("turn on the fan", False)
