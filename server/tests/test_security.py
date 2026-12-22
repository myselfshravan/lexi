"""Skill-ID enforcement and the fail-closed HTTP endpoint."""
import json

import pytest
from ask_sdk_core.exceptions import AskSdkException
from ask_sdk_model import RequestEnvelope

from conftest import TEST_SKILL_ID

OTHER_SKILL_ID = "amzn1.ask.skill.11111111-evil-1111-1111-111111111111"


def launch_envelope(app_module, application_id):
    body = {
        "version": "1.0",
        "session": {"new": True, "sessionId": "s1", "attributes": {},
                    "application": {"applicationId": application_id},
                    "user": {"userId": "u1"}},
        "context": {"System": {"application": {"applicationId": application_id},
                               "user": {"userId": "u1"},
                               "device": {"deviceId": "d1", "supportedInterfaces": {}},
                               "apiEndpoint": "https://api.amazonalexa.com"}},
        "request": {"type": "LaunchRequest", "requestId": "r1",
                    "timestamp": "2026-12-20T00:00:00Z", "locale": "en-US"},
    }
    return app_module.skill.serializer.deserialize(json.dumps(body), RequestEnvelope)


def test_other_skill_is_rejected(load_app):
    app = load_app(ALEXA_SKILL_ID=TEST_SKILL_ID)
    with pytest.raises(AskSdkException):
        app.skill.invoke(launch_envelope(app, OTHER_SKILL_ID), None)


def test_own_skill_is_served(load_app):
    app = load_app(ALEXA_SKILL_ID=TEST_SKILL_ID)
    with app.app.test_request_context("/"):
        out = app.skill.invoke(launch_envelope(app, TEST_SKILL_ID), None)
    assert "Lexi here" in out.response.output_speech.ssml


def test_unsigned_post_is_refused(load_app):
    """Signature verification is really on for the HTTP route."""
    app = load_app(ALEXA_SKILL_ID=TEST_SKILL_ID)
    r = app.app.test_client().post("/", data=json.dumps({"version": "1.0"}),
                                   content_type="application/json")
    assert r.status_code == 400


def test_missing_skill_id_fails_closed(load_app):
    app = load_app()
    r = app.app.test_client().post("/", data="{}", content_type="application/json")
    assert r.status_code == 503


def test_health_reports_skill_id_without_leaking_it(load_app):
    app = load_app(ALEXA_SKILL_ID=TEST_SKILL_ID, GROQ_API_KEY="gsk_secret_value")
    body = app.app.test_client().get("/health").get_json()
    assert body["skill_id_set"] is True and body["groq_key_set"] is True
    assert "gsk_secret_value" not in json.dumps(body)
    assert TEST_SKILL_ID not in json.dumps(body)
