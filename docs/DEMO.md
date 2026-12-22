# Live demo runbook

Demos die on setup, not on the model. Run this top to bottom before you go on.

## T-30 min — at your desk

```bash
cd server
./run.sh                                   # terminal 1: backend on :8080
```
```bash
cd server && . .venv/bin/activate
LEXI_PUBLIC_URL=https://<your-tunnel-host> python lexi_cli.py doctor
```
Every line should be **PASS** (a dry-run hub shows **WARN** — fine if that's the plan).
`doctor` exits non-zero on any FAIL; fix those first:

| FAIL | Fix |
|---|---|
| `GROQ_API_KEY` / Groq rejected | new key at console.groq.com, put it in `server/.env`, restart `./run.sh` |
| model not in your list | set `GROQ_MODEL` to one Groq lists (e.g. `openai/gpt-oss-20b`) |
| `ALEXA_SKILL_ID` not set | copy it from the Alexa console (amzn1.ask.skill…), restart |
| tunnel `/health` unreachable | is `./run.sh` running? is `cloudflared` running? `curl <tunnel>/health` |
| Home Assistant token rejected / unreachable | new long-lived token; check `HOME_HUB_URL` from this machine |

## T-10 min — dry run the script

```bash
python lexi_cli.py say "turn on the living room lights"
python lexi_cli.py say "run movie night"
python lexi_cli.py say "why is the sky blue"
```
These hit the same skill and the same hub as the Echo. If a line misfires here it will
misfire on stage — change the wording now (use the exact room and scene names from HA).

Then once on the Echo: *"Alexa, open my lexi"* → one question → *"stop"*.

## On stage

1. Put `tail -f server/logs/lexi.log` on the big screen — the `▶ / · tool / ✓ 640ms` lines
   appearing as you speak are the show.
2. Open with **"Alexa, open my lexi"** (not "ask lexi …" — the session stays open, so
   every follow-up needs no wake phrase).
3. Order that lands: a fun question → a light → a scene → a follow-up question that
   needs memory ("and how far is that?").
4. Speak in one breath; Alexa cuts the mic on long pauses.

## If something breaks live

| You hear | Means | Do |
|---|---|---|
| "My brain hiccuped" | Groq call failed or timed out | say it again; switch to `gpt-oss-20b` later |
| "I couldn't reach Home Assistant" | HA down / wrong URL | carry on with questions; check HA after |
| "I couldn't find a room called …" | name not an HA area | use the HA area name |
| Alexa's own voice: "There was a problem with the requested skill's response" | backend down or >8 s | check terminal 1; `curl localhost:8080/health` |
| Plain Alexa answers instead of Lexi | session closed | "Alexa, open my lexi" again |

## Safety notes

- Locks and alarms are refused by design — don't plan a "unlock the door" moment.
- `area: all` works ("turn off all the lights"); rehearse it once so nothing surprising is on.
