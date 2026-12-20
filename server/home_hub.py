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
import difflib
import json
import logging
import re
import time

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


# --------------------------------------------------------------------------- #
#  Home Assistant                                                              #
# --------------------------------------------------------------------------- #
# Spoken device word -> HA domain. Order matters only for readability.
DEVICE_DOMAINS = {
    "light": ("light", "lights", "lamp", "lamps", "bulb", "bulbs"),
    "fan": ("fan", "fans"),
    "climate": ("ac", "acs", "a/c", "aircon", "air conditioner", "air conditioning",
                "thermostat", "heater", "climate"),
    "cover": ("curtain", "curtains", "blind", "blinds", "shade", "shades", "shutter",
              "shutters", "gate", "gates", "garage", "garage door", "cover", "covers"),
    "switch": ("plug", "plugs", "socket", "sockets", "switch", "switches", "geyser",
               "outlet", "outlets"),
    "media_player": ("tv", "television", "media", "music", "speaker", "speakers"),
}
WORD_TO_DOMAIN = {w: d for d, words in DEVICE_DOMAINS.items() for w in words}

# Never driven by a free-text voice tool behind a public URL.
BLOCKED = re.compile(r"\b(locks?|alarms?|alarm panel|security system)\b")

GATE_WORDS = ("gate", "garage")

# (domain, action) -> service. "set" is handled separately (needs a value).
SERVICES = {
    "light": {"on": "turn_on", "off": "turn_off", "toggle": "toggle"},
    "fan": {"on": "turn_on", "off": "turn_off", "toggle": "toggle"},
    "climate": {"on": "turn_on", "off": "turn_off"},
    "cover": {"on": "open_cover", "off": "close_cover", "toggle": "toggle",
              "open": "open_cover", "close": "close_cover", "stop": "stop_cover"},
    "switch": {"on": "turn_on", "off": "turn_off", "toggle": "toggle"},
    "media_player": {"on": "turn_on", "off": "turn_off", "toggle": "toggle"},
}

WHOLE_HOUSE = ("all", "everywhere", "whole house", "house", "home", "entire house",
               "everything", "all rooms")

NOISE = {"the", "room", "area", "my", "a", "in", "scene", "mode"}

# Renders [[area name, [entity ids...]], ...] in ONE call. area_entities() also
# returns entities inherited from devices assigned to the area.
AREA_TEMPLATE = (
    "{% set ns = namespace(out=[]) %}"
    "{% for a in areas() %}"
    "{% set ns.out = ns.out + [[area_name(a), area_entities(a)]] %}"
    "{% endfor %}"
    "{{ ns.out | tojson }}"
)

CACHE_SECONDS = 60


def norm(text):
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    kept = [w for w in words if w not in NOISE]
    return " ".join(kept or words)


def best_match(spoken, names):
    """Fuzzy-pick one of `names` for a spoken phrase, or None."""
    want = norm(spoken)
    if not want:
        return None
    keyed = {norm(n): n for n in names}
    if want in keyed:
        return keyed[want]
    contains = [k for k in keyed if k and (want in k or k in want)]
    if len(contains) == 1:
        return keyed[contains[0]]
    close = difflib.get_close_matches(want, list(keyed), n=1, cutoff=0.75)
    return keyed[close[0]] if close else None


def first_number(value):
    m = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(m.group()) if m else None


def plural(word, n):
    if n == 1 or word.endswith("s"):
        return word
    return word + "s"


class HomeAssistantHub:
    """Talk to Home Assistant's REST API with a long-lived access token."""
    kind = "homeassistant"

    def __init__(self, url, token, timeout=HUB_TIMEOUT, session=None, clock=time.monotonic):
        url = url.rstrip("/")
        if url.endswith("/api"):
            url = url[:-4]
        self.base = url
        self.token = token
        self.timeout = timeout
        self.http = session or requests
        self.clock = clock
        self._areas = None      # {area name: [entity ids]}
        self._areas_at = 0.0
        self._scenes = None     # {friendly name: entity id}
        self._scenes_at = 0.0

    # -- HTTP ---------------------------------------------------------------- #
    def _req(self, method, path, body=None):
        headers = {"Authorization": f"Bearer {self.token}",
                   "Content-Type": "application/json"}
        try:
            r = self.http.request(method, self.base + path, json=body,
                                  headers=headers, timeout=self.timeout)
        except requests.RequestException as e:
            log.error("   · home assistant unreachable: %s", type(e).__name__)
            raise HubError("I couldn't reach Home Assistant.")
        if r.status_code in (401, 403):
            log.error("   · home assistant rejected the token (HTTP %s)", r.status_code)
            raise HubError("Home Assistant rejected my access token.")
        if r.status_code >= 400:
            log.error("   · home assistant HTTP %s on %s", r.status_code, path)
            raise HubError("Home Assistant refused that command.")
        return r

    # -- maps (cached) --------------------------------------------------------- #
    def areas(self):
        if self._areas is None or self.clock() - self._areas_at > CACHE_SECONDS:
            r = self._req("POST", "/api/template", {"template": AREA_TEMPLATE})
            try:
                pairs = json.loads(r.text)
                self._areas = {str(name): list(ents or []) for name, ents in pairs}
            except (ValueError, TypeError) as e:
                log.error("   · home assistant area map unreadable: %s", e)
                raise HubError("Home Assistant sent me a room list I couldn't read.")
            self._areas_at = self.clock()
        return self._areas

    def scenes(self):
        if self._scenes is None or self.clock() - self._scenes_at > CACHE_SECONDS:
            states = self._req("GET", "/api/states").json()
            self._scenes = {}
            for st in states:
                eid = st.get("entity_id", "")
                if eid.startswith("scene."):
                    name = (st.get("attributes") or {}).get("friendly_name") or \
                        eid.split(".", 1)[1].replace("_", " ")
                    self._scenes[name] = eid
            self._scenes_at = self.clock()
        return self._scenes

    def warm(self):
        try:
            self.areas()
            self.scenes()
            log.info("   home assistant ready · %d areas · %d scenes",
                     len(self._areas), len(self._scenes))
        except HubError as e:
            log.warning("   !! home assistant warm-up failed: %s", e.speech)

    def check(self):
        try:
            self._req("GET", "/api/")
            n_areas, n_scenes = len(self.areas()), len(self.scenes())
        except HubError as e:
            return "FAIL", f"hub: Home Assistant at {self.base} — {e.speech}"
        if not n_areas:
            return "WARN", (f"hub: Home Assistant at {self.base} reachable, but no areas are "
                            "set up — assign devices to areas so Lexi can find them")
        return "PASS", f"hub: Home Assistant at {self.base} · {n_areas} areas · {n_scenes} scenes"

    # -- commands -------------------------------------------------------------- #
    def _targets(self, area, device, domain):
        word = device.lower().strip()
        if area.lower().strip() in WHOLE_HOUSE:
            area_label = None
            ents = sorted({e for es in self.areas().values() for e in es})
        else:
            area_label = best_match(area, list(self.areas()))
            if area_label is None:
                raise HubError(f"I couldn't find a room called {area}.")
            ents = self.areas()[area_label]
        ents = [e for e in ents if e.startswith(domain + ".")]
        if domain == "cover":
            is_gate = lambda e: any(g in e for g in GATE_WORDS)
            if any(g in word for g in GATE_WORDS):
                ents = [e for e in ents if is_gate(e)]
            else:  # "open the curtains" must never open the gate
                ents = [e for e in ents if not is_gate(e)]
        elif domain == "switch":  # "geyser" → prefer switch.geyser_* over every plug
            stem = word.rstrip("s")
            named = [e for e in ents if stem in re.split(r"[._]", e)]
            if named:
                ents = named
        return area_label, ents

    def control(self, area, device, action, value=None):
        word = (device or "").lower().strip()
        if BLOCKED.search(word):
            return "I don't control locks or alarms by voice. That stays with you."
        domain = WORD_TO_DOMAIN.get(word) or WORD_TO_DOMAIN.get(word.rstrip("s"))
        if domain is None:
            raise HubError(f"I don't know how to control a {device} yet.")

        data = {}
        if action == "set":
            n = first_number(value)
            if n is None:
                raise HubError(f"What should I set the {device} to?")
            if domain == "light":
                service, data = "turn_on", {"brightness_pct": int(max(0, min(100, n)))}
            elif domain == "fan":
                pct = n * 20 if n <= 5 else n
                service, data = "set_percentage", {"percentage": int(max(0, min(100, pct)))}
            elif domain == "climate":
                service, data = "set_temperature", {"temperature": n}
            elif domain == "cover":
                service, data = "set_cover_position", {"position": int(max(0, min(100, n)))}
            else:
                raise HubError(f"I can't set a {device} to a value, only on or off.")
        else:
            service = SERVICES[domain].get(action)
            if service is None:
                raise HubError(f"I can't {action} a {device}.")

        area_label, ents = self._targets(area, device, domain)
        where = f"in the {area_label}" if area_label else "across the house"
        if not ents:
            raise HubError(f"I couldn't find a {device} {where}.")

        body = dict(data, entity_id=ents)
        log.info("   home (HA) > %s.%s %s %s", domain, service, ents, data or "")
        self._req("POST", f"/api/services/{domain}/{service}", body)

        verb = VERBS.get(action, action)
        tail = f" to {value}" if action == "set" else ""
        if len(ents) == 1 and area_label:
            return f"Done — {verb} the {area_label} {device}{tail}."
        return f"Done — {verb} {len(ents)} {plural(word, len(ents))} {where}{tail}."

    def scene(self, scene):
        name = best_match(scene, list(self.scenes()))
        if name is None:
            raise HubError(f"I don't have a scene called {scene}.")
        eid = self.scenes()[name]
        log.info("   home (HA) > scene.turn_on %s", eid)
        self._req("POST", "/api/services/scene/turn_on", {"entity_id": eid})
        return f"Running the {name} scene."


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
    if kind in ("homeassistant", "home_assistant", "ha"):
        if not url or not token:
            raise ValueError("HOME_HUB_TYPE=homeassistant needs HOME_HUB_URL and HOME_HUB_TOKEN")
        return HomeAssistantHub(url, token, session=session)
    raise ValueError(f"unknown HOME_HUB_TYPE {kind!r} (use dryrun, webhook or homeassistant)")
