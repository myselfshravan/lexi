#!/usr/bin/env python3
"""
lexi_cli — talk to Lexi without an Echo, and pre-flight a live demo.

  python lexi_cli.py chat              multi-turn conversation in your terminal
  python lexi_cli.py say "turn on the living room lights"   one shot, prints the reply
  python lexi_cli.py doctor            green/red checklist before a demo (exit 1 on any FAIL)

`chat` and `say` run the exact same skill object the Alexa endpoint runs (same
handlers, same Groq call, same home hub, same turns.jsonl — tagged "source": "cli"),
in-process. They don't go through HTTP, so the real endpoint keeps verifying every
request's signature, timestamp and skill ID. Only GROQ_API_KEY is needed.

Reads server/.env if present (same file run.sh uses). Add -v to see the server log lines.
"""
import argparse
import json
import logging
import os
import re
import ssl
import sys
import time
import uuid
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_SKILL_ID = "amzn1.ask.skill.lexi-cli-local"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"


def load_env():
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(os.path.join(HERE, ".env"), override=False)


def speech_text(ssml):
    return re.sub(r"<[^>]+>", "", ssml or "").strip()


# --------------------------------------------------------------------------- #
#  Simulator: Alexa-shaped envelopes → the real CustomSkill.invoke()           #
# --------------------------------------------------------------------------- #
class Simulator:
    def __init__(self, app_module):
        self.app = app_module
        # The skill enforces ALEXA_SKILL_ID when it is set, so speak as that skill.
        self.app_id = app_module.SKILL_ID or LOCAL_SKILL_ID
        self.session_id = "SessionId.cli-" + uuid.uuid4().hex
        self.attributes = {}
        self.new = True
        self.ended = False

    def _envelope(self, request):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        request = dict(request, requestId="EdwRequestId.cli-" + uuid.uuid4().hex,
                       timestamp=now, locale="en-US")
        return {
            "version": "1.0",
            "session": {"new": self.new, "sessionId": self.session_id,
                        "attributes": self.attributes,
                        "application": {"applicationId": self.app_id},
                        "user": {"userId": "amzn1.ask.account.cli"}},
            "context": {"System": {"application": {"applicationId": self.app_id},
                                   "user": {"userId": "amzn1.ask.account.cli"},
                                   "device": {"deviceId": "cli", "supportedInterfaces": {}},
                                   "apiEndpoint": "https://api.amazonalexa.com"}},
            "request": request,
        }

    def send(self, request):
        """Invoke the skill with one request; return the spoken text."""
        from ask_sdk_model import RequestEnvelope
        app = self.app
        env = app.skill.serializer.deserialize(json.dumps(self._envelope(request)),
                                               RequestEnvelope)
        with app.app.test_request_context("/", method="POST"):
            t0 = time.time()
            t = app.turn()
            t["ts"] = datetime.now().isoformat(timespec="seconds")
            t["model"] = app.MODEL
            out = app.skill.invoke(request_envelope=env, context=None)
            app.finish_turn(t, t0, 200, source="cli")
        self.new = False
        self.attributes = out.session_attributes or {}
        resp = out.response
        self.ended = getattr(resp, "should_end_session", None) is not False
        speech = resp.output_speech.ssml if resp and resp.output_speech else ""
        return speech_text(speech)

    def launch(self):
        return self.send({"type": "LaunchRequest"})

    def ask(self, text):
        return self.send({"type": "IntentRequest", "intent": {
            "name": "AskLexiIntent", "confirmationStatus": "NONE",
            "slots": {"query": {"name": "query", "value": text,
                                "confirmationStatus": "NONE"}}}})

    def stop(self):
        return self.send({"type": "IntentRequest", "intent": {
            "name": "AMAZON.StopIntent", "confirmationStatus": "NONE"}})


def load_app(verbose=False):
    sys.path.insert(0, HERE)
    import app as app_module
    if not verbose:
        app_module._console.setLevel(logging.WARNING)
    return app_module


def run_say(text, verbose=False, out=print):
    sim = Simulator(load_app(verbose))
    out(sim.ask(text))
    return 0


def run_chat(verbose=False, inp=input, out=print):
    sim = Simulator(load_app(verbose))
    out("lexi › " + sim.launch())
    out("(type to talk · 'bye' or Ctrl-D to stop)")
    while True:
        try:
            text = inp("you  › ").strip()
        except (EOFError, KeyboardInterrupt):
            out("")
            text = "bye"
        if not text:
            continue
        if text.lower() in ("bye", "quit", "exit", "stop"):
            out("lexi › " + sim.stop())
            return 0
        out("lexi › " + sim.ask(text))


def _certifi_path():
    try:
        import certifi
        return certifi.where()
    except ImportError:
        return None


# --------------------------------------------------------------------------- #
#  doctor                                                                      #
# --------------------------------------------------------------------------- #
def doctor(env=None, http=requests, out=print):
    """Print PASS/WARN/FAIL lines; return 1 if anything FAILs. Never prints a secret."""
    env = os.environ if env is None else env
    sys.path.insert(0, HERE)
    import home_hub

    results = []

    def report(level, msg):
        results.append(level)
        out(f"  {level:<4}  {msg}")

    out("Lexi doctor")
    key = env.get("GROQ_API_KEY", "").strip()
    model = env.get("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    if not key:
        report("FAIL", "GROQ_API_KEY is not set — Lexi can't think (free key: console.groq.com)")
    else:
        report("PASS", "GROQ_API_KEY is set")
        try:
            r = http.get(GROQ_MODELS_URL, headers={"Authorization": f"Bearer {key}"}, timeout=5)
            if r.status_code in (401, 403):
                report("FAIL", "Groq rejected GROQ_API_KEY")
            elif r.status_code != 200:
                report("FAIL", f"Groq answered HTTP {r.status_code}")
            else:
                ids = {m.get("id") for m in (r.json().get("data") or [])}
                if model in ids:
                    report("PASS", f"Groq reachable · model {model} available")
                else:
                    report("FAIL", f"Groq reachable, but model {model} isn't in your model list")
        except requests.RequestException as e:
            report("FAIL", f"can't reach Groq ({type(e).__name__})")

    skill_id = env.get("ALEXA_SKILL_ID", "").strip()
    if not skill_id:
        report("FAIL", "ALEXA_SKILL_ID is not set — the Echo endpoint answers 503 "
                       "(chat/say still work)")
    elif not skill_id.startswith("amzn1.ask.skill."):
        report("FAIL", "ALEXA_SKILL_ID doesn't look like amzn1.ask.skill.<uuid>")
    else:
        report("PASS", "ALEXA_SKILL_ID is set and enforced")

    try:
        hub = home_hub.make_hub(env.get("HOME_HUB_TYPE", ""), env.get("HOME_HUB_URL", "").strip(),
                                env.get("HOME_HUB_TOKEN", "").strip(), session=http)
        report(*hub.check())
    except ValueError as e:
        report("FAIL", f"hub config: {e}")

    public = env.get("LEXI_PUBLIC_URL", "").strip().rstrip("/")
    if not public:
        report("WARN", "LEXI_PUBLIC_URL not set — set it to your tunnel URL to check the "
                       "Echo path end to end")
    else:
        try:
            r = http.get(public + "/health", timeout=5)
            body = r.json() if r.status_code == 200 else {}
            if r.status_code != 200:
                report("FAIL", f"{public}/health answered HTTP {r.status_code} — is the tunnel up?")
            elif not body.get("skill_id_set"):
                report("FAIL", f"{public} is up but the server there has no ALEXA_SKILL_ID")
            else:
                report("PASS", f"{public} is live · hub {body.get('hub', '?')}")
        except (requests.RequestException, ValueError) as e:
            report("FAIL", f"can't reach {public}/health ({type(e).__name__}) — "
                           "is the backend running and the tunnel up?")

    cafile = env.get("SSL_CERT_FILE") or _certifi_path() or ssl.get_default_verify_paths().cafile
    if cafile and os.path.exists(cafile):
        report("PASS", "CA bundle found — Alexa's signing cert chain can be verified")
    else:
        report("FAIL", "no CA bundle — every Alexa signature check will fail; "
                       "pip install certifi or set SSL_CERT_FILE")

    fails = results.count("FAIL")
    out(f"\n{'READY' if not fails else 'NOT READY'} — {results.count('PASS')} pass, "
        f"{results.count('WARN')} warn, {fails} fail")
    return 1 if fails else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="lexi_cli.py", description="Talk to Lexi without an Echo.")
    p.add_argument("-v", "--verbose", action="store_true", help="show server log lines")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat", help="multi-turn conversation")
    say = sub.add_parser("say", help="one-shot: print Lexi's reply")
    say.add_argument("text", nargs="+")
    sub.add_parser("doctor", help="pre-demo checklist")
    args = p.parse_args(argv)
    load_env()
    if args.cmd == "doctor":
        return doctor()
    if args.cmd == "say":
        return run_say(" ".join(args.text), args.verbose)
    return run_chat(args.verbose)


if __name__ == "__main__":
    sys.exit(main())
