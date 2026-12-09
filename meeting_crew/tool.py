"""A CrewAI tool for generating and reading a completed meeting's recap."""

import asyncio
import json
import os
from pathlib import Path
from sqlite3 import OperationalError

import httpx
from crewai.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from meeting_crew.contracts import Recap, SafeID, Webhook
from meeting_crew.pipeline import DEFAULT_GEMINI_MODEL, gemini_api_key
from meeting_crew.processing import RecapSettings, process_run
from meeting_crew.resources import FIXTURES
from meeting_crew.source import TranscriptUnavailable
from meeting_crew.store import Store, WorkerBusy


class RecapInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bot_id: SafeID = Field(description="MeetStream bot ID for the completed meeting.")


class MeetStreamRecapTool(BaseTool):
    """Generate one cited recap and review draft per bot in a local output directory."""

    name: str = "meetstream_meeting_recap"
    description: str = (
        "Get the cited decisions, action items, risks, open questions and follow-up draft "
        "for a completed MeetStream bot. Returns JSON with recap and followup_draft."
    )
    args_schema: type[BaseModel] = RecapInput
    output_dir: Path = Field(default_factory=lambda: Path(os.getenv("OUTPUT_DIR", "out")))
    demo: bool = False

    def _run(self, bot_id: str) -> str:
        # BaseTool.run accepts positional calls as well as schema-validated keyword calls.
        bot_id = RecapInput(bot_id=bot_id).bot_id
        if self.demo:
            fixture = Webhook.model_validate_json((FIXTURES / "webhook.json").read_bytes())
            if bot_id != fixture.bot_id:
                raise ValueError("Demo mode accepts only the bundled fixture bot ID.")
            config = RecapSettings(output_dir=self.output_dir)
        else:
            config = RecapSettings(
                output_dir=self.output_dir,
                source="meetstream",
                model_mode="gemini",
                meetstream_api_key=os.getenv("MEETSTREAM_API_KEY", ""),
                gemini_api_key=gemini_api_key(),
                gemini_model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
            )

        store = Store(self.output_dir)
        try:
            with store.own_worker():
                store.enqueue(bot_id)
                job = store.take(bot_id)
                if job is not None:
                    self._process_job(store, config, *job)
        except WorkerBusy:
            # An active webhook listener can still serve a published result through this tool.
            pass

        try:
            row = store.status(bot_id)
        except OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            row = None  # The owner has the lock and is still initializing the ledger.
        if row is None or row[1] != "processed":
            raise RuntimeError(
                "Another worker owns this output directory. Retry after processing, "
                "or configure a separate output_dir for on-demand generation."
            )
        folder = store.destination(bot_id, row[0])
        recap = Recap.model_validate_json((folder / "recap.json").read_bytes())
        if (recap.bot_id, recap.run_id) != (bot_id, row[0]):
            raise ValueError("Saved recap identity does not match the requested meeting.")
        draft = (folder / "followup_draft.md").read_text(encoding="utf-8")
        return json.dumps(
            {"recap": recap.model_dump(mode="json"), "followup_draft": draft}, ensure_ascii=False
        )

    @staticmethod
    def _process_job(store: Store, config: RecapSettings, bot_id: str, pinned_run_id: str | None) -> None:
        try:
            process_run(store, config, bot_id, pinned_run_id)
        except Exception as exc:
            store.finish(bot_id, succeeded=False)
            # Only return diagnostics that cannot contain transcript text or API keys to the calling agent.
            if isinstance(exc, TranscriptUnavailable):
                raise RuntimeError(str(exc)) from None
            if isinstance(exc, httpx.HTTPStatusError):
                raise RuntimeError(f"Model provider returned HTTP {exc.response.status_code}.") from None
            raise RuntimeError(f"Meeting recap failed ({type(exc).__name__}).") from None
        store.finish(bot_id, succeeded=True)

    async def _arun(self, bot_id: str) -> str:
        return await asyncio.to_thread(self._run, bot_id)
