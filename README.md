# Lexi 🎙️ — a self-hosted Groq brain for your Echo

[![CI](https://github.com/myselfshravan/lexi/actions/workflows/ci.yml/badge.svg)](https://github.com/myselfshravan/lexi/actions/workflows/ci.yml)

A custom Alexa skill for the Echo Dot that **never rejects a question** *and* **controls your entire smart home in plain English** — powered by **Groq**, self-hosted on your own machine, for **free**. A Jarvis you own, running before Alexa+ shipped.

**⚡ 0.86 s median voice round-trip** (Groq median 0.81 s, measured on a real Echo) · **🏠 speaks Home Assistant natively — so it drives Control4, KNX, Zigbee, Z-Wave, Wiser, Hue** · **🔒 verified-only: signature, timestamp and skill ID on every request** · **🧪 55 offline tests**

Say **"Alexa, open my lexi"** → ask it anything, or just tell it: *turn on the living room lights, set the bedroom AC to 22, open the gate, run movie night.* It runs on your LAN, not a cloud Lambda, so it talks to your home hub directly — something cloud Alexa can't.

📖 **Full story:** [BLOG.md](./BLOG.md) — *"I custom-built a skill for my Echo Dot that never rejects a question and controls my entire home — it runs on Groq now."*

---

## Try it in 60 seconds — no Echo needed

All you need is a free [Groq key](https://console.groq.com/keys).

```bash
git clone https://github.com/myselfshravan/lexi && cd lexi/server
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export GROQ_API_KEY=gsk_...
python lexi_cli.py chat
```

```
lexi › Hey, Lexi here. What's on your mind?
you  › turn on the living room lights
lexi › Done — turned on the living room light.
you  › why is the sky blue
lexi › Sunlight scatters off air molecules, and blue light scatters the most...
```

`lexi_cli.py` runs **the exact skill the Echo runs** — same handlers, same Groq call, same home hub — in-process. One-shot: `python lexi_cli.py say "run movie night"`.

---

## Demo

```
You: "Alexa, open my lexi"        →  "Hey, Lexi here. What's on your mind?"
You: "turn on the living room lights"
     ▶ IntentRequest [AskLexiIntent]
     · tool  control_home(area='living room', device='light', action='on')
     home (HA) > light.turn_on ['light.living_room_ceiling', 'light.living_room_lamp']
     ✓ 640ms
     →  "Done — turned on 2 lights in the Living Room."
You: "why is the sky blue"        →  (Groq answer in ~0.8s)
```

> 🎥 A clip of the Echo running the house + terminal: see [docs/CAPTURE.md](./docs/CAPTURE.md). Going on stage? [docs/DEMO.md](./docs/DEMO.md) is the runbook.

---

## How it works

```mermaid
flowchart LR
    U(["🗣️ 'Alexa, open my lexi'"]) --> A[Alexa cloud<br/>speech → intent]
    A -- "HTTPS, signed" --> T[Cloudflare tunnel]
    T --> F["Flask app (your machine)<br/>verifies signature · timestamp · skill ID"]
    C(["⌨️ lexi_cli.py chat / say"]) -. in-process .-> S
    F --> S[Lexi skill]
    S -- "one round-trip" --> G[Groq<br/>gpt-oss-120b]
    S -- tools --> H{HOME_HUB_TYPE}
    H --> D[dryrun<br/>log + confirm]
    H --> W[webhook<br/>your own bridge]
    H --> HA[Home Assistant REST]
    HA --> X[Control4 · KNX · Zigbee · Z-Wave · Wiser · Hue]
```

Groq function-calling turns plain speech into the right action — in **one** Groq round-trip, so even home commands land well inside Alexa's ~8 s limit:

| You say | Groq calls | Home Assistant gets |
|---|---|---|
| "turn on the living room lights" | `control_home(area="living room", device="light", action="on")` | `light.turn_on` on every light in *Living Room* |
| "set the bedroom AC to 22" | `control_home(area="bedroom", device="ac", action="set", value="22")` | `climate.set_temperature` `temperature: 22` |
| "fan to speed 3" | `control_home(…, device="fan", action="set", value="3")` | `fan.set_percentage` `percentage: 60` |
| "open the main gate" | `control_home(area="garden", device="gate", action="open")` | `cover.open_cover` on the gate only |
| "movie night" | `run_scene(scene="movie night")` | `scene.turn_on` → *Movie Night* |
| "why is the sky blue" | *(no tool — just answers)* | — |

## Wire your real home (Home Assistant)

Lexi speaks Home Assistant's REST API directly. Anything HA controls, Lexi controls by voice — including **Control4** through HA's official local integration (lights, climate, Room Media).

```bash
# server/.env
HOME_HUB_TYPE=homeassistant
HOME_HUB_URL=http://homeassistant.local:8123
HOME_HUB_TOKEN=<long-lived access token: HA → your profile → Security>
```

```bash
python lexi_cli.py doctor     # green = Lexi can see your rooms and scenes
python lexi_cli.py say "turn off all the lights"
```

- **Rooms** come from your HA areas, fetched in one call and cached; *"the bedroom"* finds *Master Bedroom*. *"all"* means the whole house.
- **Devices:** lights · fans (speed 1–5 or %) · ACs/thermostats (°C) · curtains/blinds/shades (position %) · gates/garage · plugs/geysers · TVs/media.
- **Scenes** match your HA scene names.
- **Truthful replies:** *"Done — turned on 2 lights in the Living Room."* · *"I couldn't find a fan in the Garden."* · *"I couldn't reach Home Assistant."* — never a fake "Done".
- **Safe by design:** curtains never move the gate (and vice versa); **locks and alarms are refused**; the token is never logged.

No HA? `HOME_HUB_TYPE=webhook` POSTs a small JSON command to any bridge you run (Node-RED, n8n, your own script). Leave it unset for **dry-run**: Lexi understands, confirms and logs every command without firing anything — perfect for a first demo.

## Features

- 🏠 **Natural-language home control** — rooms, devices, scenes, via a pluggable hub (`dryrun` · `webhook` · `homeassistant`)
- 🧠 **Never says "I don't know"** — Groq answers anything in under a second
- 🔁 Multi-turn memory + a custom persona ("Lexi")
- ⌨️ **`lexi_cli.py`** — chat with the real skill in your terminal; `doctor` pre-flights a live demo
- 📊 Clean per-turn logs + a `turns.jsonl` metrics file (latency, tokens, tools)
- 🔒 Alexa signature + timestamp verification **and an enforced skill ID** — no other skill can use your endpoint
- 💸 Free (Groq free tier + your own machine)

## Quickstart (the Echo)

**1. Backend**
```bash
cd server
cp .env.example .env      # add GROQ_API_KEY + ALEXA_SKILL_ID (hub settings optional)
./run.sh                  # Flask on :8080
```

**2. Expose it** (Cloudflare named tunnel = permanent; or `cloudflared tunnel --url http://localhost:8080` for a quick test)

**3. Create the Alexa skill** (developer.amazon.com → Create Skill)
- Custom model, **Provision your own** hosting
- Invocation: **`my lexi`** (2+ words; avoid a leading "hey")
- Import the model from [`skill-package/`](./skill-package/); set **Endpoint → HTTPS** to your tunnel URL; **Build Model**
- Add the **locale that matches your Echo's language** (e.g. English (India))

**4. Check everything** — `LEXI_PUBLIC_URL=https://<your-tunnel> python lexi_cli.py doctor`

Full setup: [`server/README.md`](./server/README.md).

## Security

- Every request's **signature and timestamp** are verified by the ASK SDK.
- The **skill ID is enforced**: a request from any other skill is rejected. With `ALEXA_SKILL_ID` unset the endpoint answers **503** to every Alexa request — it fails closed.
- The terminal simulator calls the skill in-process; there is **no** switch that turns verification off on the HTTP endpoint.
- Locks and alarm panels are never exposed to the voice tool. Secrets never appear in logs, `/health` or `doctor` output.

## Repo layout

```
lexi/
├── README.md            # you are here
├── BLOG.md              # the full story
├── docs/                # DEMO.md runbook, CAPTURE.md
├── server/              # ← run this
│   ├── app.py           #   Flask + Groq skill backend
│   ├── home_hub.py      #   dry-run / webhook / Home Assistant adapters
│   ├── lexi_cli.py      #   chat · say · doctor
│   └── tests/           #   pytest, fully offline
├── skill-package/       # Alexa interaction model
└── lambda/              # reference: Alexa-hosted version
```

## The 8 gotchas (that cost a day)

| # | Wall | Fix |
|---|------|-----|
| 1 | Invocation must be 2+ words | `my lexi`, not `lexi` |
| 2 | Duplicate invocation names route randomly | one name; disable dupes |
| 3 | macOS python.org has no CA bundle → signature cert fetch fails | Lexi defaults `SSL_CERT_FILE` to certifi; `doctor` checks it |
| 4 | ASK SDK calls handlers with kwargs | params must be `handler_input` / `exception` |
| 5 | Endpoint change ignored | rebuild the model |
| 6 | "hey <name>" not recognized when spoken | pick a name without a leading "hey" |
| 7 | Tool loop = 2–3 Groq calls → blows Alexa's ~8 s limit | one Groq round-trip; tools return the spoken sentence |
| 8 | `Dialog.ElicitSlot` rejected without a dialog model | plain reprompt + broad catch-all sample utterances |

Plus: build your skill for the **locale your Echo is set to**.

## Tests

```bash
cd server && pip install -r requirements-dev.txt && pytest -q
```

55 tests, no network, no keys: skill-ID enforcement, the fail-closed endpoint, the Groq/tool path, every Home Assistant action, scenes, hub failures, the simulator and `doctor`.

## Why self-hosted?

Self-hosting is what makes the home control possible — Lexi runs on your LAN, so it reaches your smart-home hub directly (a cloud Lambda can't). You also get real logs, any model, and full control. *(Amazon's one-click "Alexa-hosted" option also just didn't work on my account — no runtime logs ever appeared — but self-hosting is the better path regardless.)*

---

Built by [@myselfshravan](https://github.com/myselfshravan). PRs and stars welcome ⭐
