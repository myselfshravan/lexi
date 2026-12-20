"""
Home hub adapters — how Lexi's `control_home` / `run_scene` tools reach real devices.

Pick one with HOME_HUB_TYPE (reuses HOME_HUB_URL / HOME_HUB_TOKEN):

  dryrun         understand + confirm + log the command, fire nothing (safe for demos)
  webhook        POST a small JSON command to HOME_HUB_URL (your own bridge / Node-RED / n8n)
  homeassistant  call Home Assistant's REST API directly — so Lexi drives anything HA
                 drives: Control4, KNX, Zigbee, Z-Wave, Wiser, Hue...

HOME_HUB_TYPE unset keeps the original behaviour: webhook if HOME_HUB_URL is set,
otherwise dry-run.

Every adapter returns a sentence Lexi can speak as-is, or raises HubError whose
`.speech` is a truthful spoken explanation ("I couldn't reach the home hub.").
Tokens are never logged.
"""
import logging

import requests

log = logging.getLogger("lexi")

HUB_TIMEOUT = 1.5  # seconds per hub call — keeps a turn under Alexa's ~8 s limit

VERBS = {"on": "turned on", "off": "turned off", "toggle": "toggled",
         "open": "opened", "close": "closed", "stop": "stopped", "set": "set"}


class HubError(Exception):
    """A hub failure with a sentence that can be spoken to the user verbatim."""

    def __init__(self, speech):
        super().__init__(speech)
        self.speech = speech


def confirm(area, device, action, value=None):
    """The classic dry-run / webhook confirmation line."""
    tail = f" to {value}" if value else ""
    return f"Done — {VERBS.get(action, action)} the {area} {device}{tail}."


class DryRunHub:
    kind = "dryrun"

    def control(self, area, device, action, value=None):
        log.info("   home (DRY-RUN) > %s", {"type": "control", "area": area, "device": device,
                                            "action": action, "value": value})
        return confirm(area, device, action, value)

    def scene(self, scene):
        log.info("   home (DRY-RUN) > %s", {"type": "scene", "scene": scene})
        return f"Running the {scene} scene."

    def warm(self):
        pass

    def check(self):
        return "WARN", "hub: dry-run — commands are understood and logged, nothing is fired"


class WebhookHub:
    """POST {"type": "control"|"scene", ...} to one URL. Same payload as Lexi v1."""
    kind = "webhook"

    def __init__(self, url, token="", timeout=HUB_TIMEOUT, session=None):
        self.url = url
        self.token = token
        self.timeout = timeout
        self.http = session or requests

    def _post(self, payload):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            r = self.http.post(self.url, json=payload, headers=headers, timeout=self.timeout)
            r.raise_for_status()
        except requests.RequestException as e:
            log.error("   · hub error: %s", type(e).__name__)
            raise HubError("I couldn't reach the home hub.")

    def control(self, area, device, action, value=None):
        self._post({"type": "control", "area": area, "device": device,
                    "action": action, "value": value})
        return confirm(area, device, action, value)

    def scene(self, scene):
        self._post({"type": "scene", "scene": scene})
        return f"Running the {scene} scene."

    def warm(self):
        pass

    def check(self):
        # Don't POST here: a probe would fire a real command on some bridges.
        return "PASS", f"hub: webhook → {self.url} (not probed, to avoid firing a command)"


def make_hub(kind="", url="", token="", session=None):
    """Build the adapter from HOME_HUB_TYPE / HOME_HUB_URL / HOME_HUB_TOKEN values."""
    kind = (kind or "").strip().lower()
    if not kind:
        kind = "webhook" if url else "dryrun"
    if kind == "dryrun":
        return DryRunHub()
    if kind == "webhook":
        if not url:
            raise ValueError("HOME_HUB_TYPE=webhook needs HOME_HUB_URL")
        return WebhookHub(url, token, session=session)
    raise ValueError(f"unknown HOME_HUB_TYPE {kind!r} (use dryrun, webhook or homeassistant)")
