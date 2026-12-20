# Lexi — self-hosted backend (Flask + Groq + Cloudflare tunnel)

Runs the Alexa skill on your own machine instead of Amazon's hosted Lambda
(which is broken account-wide — the runtime Lambda is never invoked). Alexa POSTs
signed HTTPS requests through a Cloudflare tunnel to this Flask app, which verifies
the signature, timestamp and skill ID, calls Groq, and drives your home hub.

```
Echo ──speech──> Alexa ──HTTPS(signed)──> cloudflared ──> Flask (app.py) ──> Groq
                                                               └──> home_hub.py ──> Home Assistant / webhook / dry-run
```

**No Echo yet?** `python lexi_cli.py chat` talks to the same skill from your terminal —
only `GROQ_API_KEY` needed. See "Terminal simulator & doctor" below.

## What you need
- This folder, Python 3.9+
- A Groq key: console.groq.com → API Keys
- `cloudflared` installed (you have it)
- An Alexa skill with **"Provision your own"** hosting (Alexa-hosted can't point
  at a custom endpoint). See "Create the skill" below.

## 1. Configure
```bash
cd server
cp .env.example .env
# edit .env: set GROQ_API_KEY and ALEXA_SKILL_ID (the amzn1.ask.skill.xxx id)
```

## 2. Run the backend
```bash
./run.sh
```
First run makes a venv + installs deps, then starts on http://localhost:8080.
Health check: `curl http://localhost:8080/health` → model, hub mode, and whether the
Groq key / skill ID are set (never their values).

`ALEXA_SKILL_ID` is **enforced**: requests from any other skill are rejected, and with it
unset every Alexa POST gets **HTTP 503** (fail closed).

## 3. Expose it over HTTPS (Cloudflare tunnel)

**Quick test** (random URL, no setup):
```bash
cloudflared tunnel --url http://localhost:8080
# prints https://<random>.trycloudflare.com
```

**Permanent** (own domain, survives reboots) — a dedicated named tunnel run as a
user LaunchAgent, so it never touches your other tunnels:
```bash
cloudflared tunnel create lexi
cloudflared tunnel route dns lexi lexi.yourdomain.dev
```
`~/.cloudflared/lexi.yml`:
```yaml
tunnel: <lexi-tunnel-id>
credentials-file: /Users/you/.cloudflared/<lexi-tunnel-id>.json
ingress:
  - hostname: lexi.yourdomain.dev
    service: http://localhost:8080
  - service: http_status:404
```
Run it permanently via a LaunchAgent (`~/Library/LaunchAgents/com.lexi.tunnel.plist`
with `ProgramArguments` = `cloudflared tunnel --config ~/.cloudflared/lexi.yml run lexi`,
`RunAtLoad` + `KeepAlive` true), then:
```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.lexi.tunnel.plist
```
The tunnel is now permanent; you only run the backend (step 2) when you want Lexi
answering. When the backend is down, the URL returns 502 — harmless.

## 4. Point Alexa at it
Alexa console → your skill → **Build → Endpoint**:
- Service Endpoint Type: **HTTPS**
- Default Region: `https://<your-tunnel-host>/`  (the tunnel URL, with trailing `/`)
- SSL cert dropdown:
  - `*.trycloudflare.com` → **"sub-domain of a domain that has a wildcard
    certificate from a certificate authority"**
  - your own domain → **"has a certificate from a trusted certificate authority"**
- **Save Endpoints**, then **Build → Build skill**.

## 5. Test
Alexa console **Test** tab (Development) or the Echo: *"open my lexi"*.
Watch `./run.sh`'s console — every turn logs the request, Groq call, tools, and
the spoken reply.

## 6. Wire your home

Pick a hub with `HOME_HUB_TYPE` in `.env`:

| `HOME_HUB_TYPE` | Needs | What happens |
|---|---|---|
| *(unset)* / `dryrun` | nothing | Lexi understands, confirms and logs commands; nothing fires |
| `webhook` | `HOME_HUB_URL` (+ optional `HOME_HUB_TOKEN`, sent as Bearer) | POSTs `{"type":"control","area","device","action","value"}` or `{"type":"scene","scene"}` |
| `homeassistant` | `HOME_HUB_URL` (e.g. `http://homeassistant.local:8123`) + `HOME_HUB_TOKEN` (long-lived access token) | calls HA's REST API directly |

(Unset type with `HOME_HUB_URL` set = `webhook`, exactly like before.)

**Home Assistant details**
- Rooms = HA **areas** (assign your devices to areas). The area → entity map is one
  `POST /api/template` call, cached 60 s and pre-loaded at startup.
- Device words → domains: light/lamp → `light` · fan → `fan` · ac/thermostat/heater →
  `climate` · curtain/blind/shade/shutter/gate/garage → `cover` · plug/socket/geyser →
  `switch` · tv/music/speaker → `media_player`.
- `set` values: light brightness %, fan speed 1–5 (×20) or %, AC °C, cover position %.
- Covers: "curtains" never includes entities with *gate*/*garage* in their id, and
  "gate" only includes those.
- Scenes: matched against your HA scene friendly names → `scene.turn_on`.
- Locks and alarm panels are refused. The token is never logged.
- Control4: install HA's official **Control4** integration — its lights, thermostats and
  Room Media then appear in HA areas and Lexi drives them.
- Each HA call times out after 1.5 s and Groq after 5 s, so a turn stays under Alexa's ~8 s.

## 7. Terminal simulator & doctor

```bash
. .venv/bin/activate
python lexi_cli.py chat                          # multi-turn, like the Echo
python lexi_cli.py say "set the bedroom ac to 22"  # one shot
python lexi_cli.py -v say "run movie night"      # also show the server log lines
python lexi_cli.py doctor                        # pre-demo checklist, exit 1 on any FAIL
```
`chat`/`say` call the same skill in-process (turns are logged to `turns.jsonl` with
`"source": "cli"`). They bypass HTTP, so the real endpoint's verification is untouched.

`doctor` checks: Groq key + reachability + model, skill ID, hub (for Home Assistant: API
up, token accepted, areas and scenes found), your public tunnel's `/health` (set
`LEXI_PUBLIC_URL`), and the CA bundle. Full runbook: [`../docs/DEMO.md`](../docs/DEMO.md).

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q          # offline: HTTP is mocked, no keys needed
```

## Notes
- The free `trycloudflare.com` URL changes each time you restart cloudflared —
  re-paste it into the Endpoint and rebuild. A named tunnel avoids this.
- Keep both the server and cloudflared running for the skill to work.
- Add tools: extend `TOOLS` + `TOOL_FUNCS` in `app.py`. Because this runs on
  your machine, tools here CAN reach your home LAN (dashcam, Home Assistant, etc.) —
  unlike the cloud-hosted version.
