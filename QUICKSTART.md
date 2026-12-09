# Quickstart

## Try the installed tool

From a Python 3.12 or 3.13 project on macOS or Linux, install with the Git command in the [README](README.md#use-it-in-a-crewai-agent). To install a local checkout instead, run `uv add /absolute/path/to/crewai-meeting-recap` from your host project. The examples below use that project's environment.

Run the tool against the bundled fictional meeting. The bot ID here belongs to the fixture. Demo mode reads recorded model responses and needs no API keys.

```sh
uv run python - <<'PYTHON'
import json
from pathlib import Path

from meeting_crew import MeetStreamRecapTool

tool = MeetStreamRecapTool(demo=True, output_dir=Path("out/demo"))
result = json.loads(tool.run(bot_id="7eab5c45-6480-4019-9ef1-488671e7b031"))
print(result["followup_draft"])
print(len(result["recap"]["scribe"]["action_items"]), "action items")
PYTHON
```

Expect a draft marked for human review and `3 action items`. Open `out/demo/<bot_id>/<run_id>/` for the saved recap and draft. Calling the tool again returns the same output.

For a completed real meeting, set `MEETSTREAM_API_KEY` and `GEMINI_API_KEY` in your host process. Construct `MeetStreamRecapTool(output_dir=Path("out/live"))` and pass the recording bot's ID. This on-demand path talks directly to MeetStream and Gemini. The signing secret is needed only for the HTTP receiver. Use a separate output directory for each workspace and for the demo.

## Run the fixture demo

To exercise the webhook with the **installed** plugin, run these commands from the same working directory in your host project:

```sh
uv run crewai-meeting-recap start
uv run crewai-meeting-recap replay
uv run crewai-meeting-recap stop
```

The launcher reads `.env` in that directory. On a fresh demo, the first HTTP delivery should return `202 accepted` and the second `200 duplicate`.

For the equivalent **source checkout** workflow, install Git, `make`, and uv. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```sh
git clone https://github.com/Arjun220905/crewai-meeting-recap.git
cd crewai-meeting-recap
make start
make replay
make stop
```

`make start` launches a background server and prints its port and log path. The first start needs internet access to install dependencies. The bundled demo runs with the default settings and needs zero credentials.

Look for `202 accepted` on the first delivery and `200 duplicate` on replay. Open the output folder printed by `make replay`. It contains `recap.json` and `followup_draft.md`. The script checks the fixture's decisions and owners, transcript citations, draft reference IDs, and unchanged file contents after replay.

If you've already run the demo, a repeat should return `duplicate`. To see a new first delivery, point start and replay at a fresh directory inside `out/`. Stop any already-running server first.

```sh
OUTPUT_DIR=out/fresh-demo make start
OUTPUT_DIR=out/fresh-demo make replay
make stop
```

## Check Gemini with the fictional transcript

Set `GEMINI_API_KEY` in your local `.env` or export it in your shell, then run `make test-live`.

To also test the installed tool against MeetStream, export `MEETSTREAM_TEST_BOT_ID` for a completed test meeting whose transcript is available, set `MEETSTREAM_API_KEY`, and run `make test-live` from the checkout. The test compares the result to the transcript and repeats the call to verify file reuse.

The Gemini-only check runs the three roles using the fictional meeting and the live Gemini API. The default model is `gemini-3.5-flash-lite`. The test skips if the API key is missing. The app accepts `GOOGLE_API_KEY` as a fallback. [Gemini API keys](https://aistudio.google.com/docs/api-key)

## Run with a live meeting

The instructions below use a source checkout. With an installed plugin, substitute `uv run crewai-meeting-recap start` and `uv run crewai-meeting-recap stop` for their Make targets, and create a local `.env` with the displayed settings.

Use a test workspace and a meeting whose participants have agreed to recording and transcript processing. You need a MeetStream API key, a Gemini API key, and a public HTTPS endpoint pointed at the local listener.

1. Stop the demo with `make stop`. On first setup, run `cp .env.example .env`. Set the MeetStream and Gemini API keys and the options below in `.env`. You'll fill in the signing secret after creating the webhook. [.env.example](.env.example)

   ```dotenv
   TRANSCRIPT_SOURCE=meetstream
   LLM_MODE=gemini
   OUTPUT_DIR=out/live
   MEETSTREAM_API_KEY=
   GEMINI_API_KEY=
   MEETSTREAM_WEBHOOK_SECRET=
   ```

2. Point an HTTPS tunnel or reverse proxy at `127.0.0.1:3000`. For example, with ngrok configured, run `ngrok http 3000` in another terminal. In MeetStream, open **Configure → Webhooks → Add Webhook**. Set the URL to your HTTPS host followed by `/webhook`, and subscribe to `transcription.processed`. Save the generated signing secret to `MEETSTREAM_WEBHOOK_SECRET` in `.env`. [Local tunnel setup](https://docs.meetstream.ai/guides/webhooks/local-webhook-server) · [Workspace webhook setup](https://docs.meetstream.ai/guides/webhooks/workspace-webhooks)
3. Run `make start`. Visit `/health` through the public URL and confirm it returns `{"status":"ok"}`. Start a MeetStream bot in the test call with a **post-call** transcription provider. End the meeting after a short discussion. [Post-call transcription setup](https://docs.meetstream.ai/guides/transcription-recordings/post-call-transcription)
4. In the MeetStream webhook delivery log, look for HTTP `202`. Check `.run/server.log` for a processed run, then open `recap.json` and `followup_draft.md` under `out/live/<bot_id>/<run_id>/`. Compare the recap and draft with the relevant transcript lines. Resend the delivery from the webhook log and confirm it returns `200 duplicate` and leaves both files unchanged.
5. Run `make stop`. Close the temporary tunnel and disable its test webhook when finished.

The app receives the signed workspace notification, reads the transcript from MeetStream, and sends the text to Gemini. It saves the recap and draft to disk. Keep `.env`, live logs, and generated files local.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `make start` fails | Check `.run/server.log`. If port 3000 is busy, set `PORT=3001` in `.env` and use that port for the tunnel too. |
| Tool reports that another worker owns its output directory | A listener or another tool call is processing meetings there. Completed results can be read from that directory. Wait for the webhook to finish, or select a separate output directory to generate on demand. |
| Signature rejected | Copy the signing secret for this workspace endpoint into `.env` and restart. Confirm the delivery is a signed workspace event and the clock is correct. |
| Event accepted but files are missing | HTTP 202 means the worker queued it. Check the log for transcript or provider errors. Fix the cause and resend the event to this endpoint. |
| Meeting finishes without a transcription event | Confirm the bot used a post-call transcription provider and check transcript status in the MeetStream dashboard. |
| Gemini smoke skipped | Save `GEMINI_API_KEY` or `GOOGLE_API_KEY` and repeat `make test-live`. |
| A fixture replay reports a duplicate | The ledger already has the run. Use a fresh directory under `out/` to exercise the first delivery again. |
