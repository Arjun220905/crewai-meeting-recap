"""Shared post-call processing for the CrewAI tool and webhook worker."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import httpx

from meeting_crew.pipeline import DEFAULT_GEMINI_MODEL, GeminiModel, RecordedLLM, run_crew
from meeting_crew.resources import FIXTURES
from meeting_crew.source import API_URL, fetch_fixture, fetch_live
from meeting_crew.store import Store

TranscriptSource = Literal["fixture", "meetstream"]
ModelMode = Literal["recorded", "gemini"]


@dataclass(frozen=True)
class RecapSettings:
    output_dir: Path = Path("out")
    fixture_dir: Path = FIXTURES
    source: TranscriptSource = "fixture"
    model_mode: ModelMode = "recorded"
    meetstream_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL

    def __post_init__(self) -> None:
        if self.source == "meetstream" and not self.meetstream_api_key:
            raise ValueError("MEETSTREAM_API_KEY is required for TRANSCRIPT_SOURCE=meetstream")
        if self.model_mode == "gemini" and not self.gemini_api_key:
            raise ValueError("GEMINI_API_KEY or GOOGLE_API_KEY is required for LLM_MODE=gemini")
        if self.source == "meetstream" and self.model_mode == "recorded":
            raise ValueError("TRANSCRIPT_SOURCE=meetstream requires LLM_MODE=gemini")


def process_run(store: Store, config: RecapSettings, bot_id: str, pinned_run_id: str | None) -> None:
    if pinned_run_id is not None and store.published(bot_id, pinned_run_id):
        return
    if config.source == "meetstream":
        with httpx.Client(base_url=API_URL, timeout=10, trust_env=False, follow_redirects=False) as client:
            run_id, segments = fetch_live(client, bot_id, pinned_run_id, config.meetstream_api_key)
    else:
        run_id, segments = fetch_fixture(config.fixture_dir, bot_id, pinned_run_id)
    store.pin(bot_id, run_id)
    if config.model_mode == "gemini":
        with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
            scribe, analyst, draft = run_crew(
                segments, GeminiModel(config.gemini_model, config.gemini_api_key, client)
            )
    else:
        model = RecordedLLM(config.fixture_dir / "crew_responses.json")
        scribe, analyst, draft = run_crew(segments, model)
    store.publish(bot_id, run_id, scribe, analyst, draft)
