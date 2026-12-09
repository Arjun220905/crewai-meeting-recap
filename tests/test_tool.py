import asyncio
import json

import pytest
from crewai import Agent, BaseLLM, Crew, Task
from pydantic import ValidationError

from meeting_crew import MeetStreamRecapTool
from meeting_crew.resources import FIXTURES
from meeting_crew.store import Store

BOT = json.loads((FIXTURES / "webhook.json").read_text())["bot_id"]


class RequestRecap(BaseLLM):
    """Deterministic outer agent that selects the plugin via CrewAI's tool protocol."""

    def call(self, messages, *args, **kwargs):
        return f'Thought: Use the recap tool.\nAction: meetstream_meeting_recap\nAction Input: {{"bot_id":"{BOT}"}}'


def test_host_crew_invokes_tool_and_reuses_its_result(tmp_path):
    tool = MeetStreamRecapTool(demo=True, output_dir=tmp_path, result_as_answer=True)
    reviewer = Agent(
        role="Meeting reviewer",
        goal="Retrieve the cited recap",
        backstory="You review completed meetings.",
        tools=[tool],
        llm=RequestRecap(model="fixture-reviewer"),
        max_iter=2,
    )
    task = Task(description=f"Use your tool for {BOT}", expected_output="The tool result.", agent=reviewer)
    result = Crew(agents=[reviewer], tasks=[task], cache=False, tracing=False).kickoff()
    payload = json.loads(result.raw)
    folder = tmp_path / BOT / payload["recap"]["run_id"]
    assert payload["recap"] == json.loads((folder / "recap.json").read_bytes())
    assert payload["followup_draft"] == (folder / "followup_draft.md").read_text()
    assert payload == json.loads(asyncio.run(tool.arun(bot_id=BOT)))


def test_agent_controls_only_the_bot_id_and_cannot_read_another_fixture(tmp_path):
    tool = MeetStreamRecapTool(demo=True, output_dir=tmp_path)
    assert set(tool.args_schema.model_json_schema()["properties"]) == {"bot_id"}
    with pytest.raises((ValueError, ValidationError)):
        tool.run("../other-meeting")
    with pytest.raises(ValueError, match="fixture bot"):
        tool.run(bot_id="other-bot")
    assert list(tmp_path.iterdir()) == []


def test_on_demand_leaves_another_meetings_queue_entry_alone(tmp_path):
    store = Store(tmp_path)
    with store.own_worker():
        store.enqueue("other-bot")
    tool = MeetStreamRecapTool(demo=True, output_dir=tmp_path)
    result = tool.run(bot_id=BOT)
    assert store.status("other-bot") == (".pending", "queued")
    with store.own_worker():
        assert tool.run(bot_id=BOT) == result


def test_failed_provider_output_is_private_and_retryable(tmp_path, monkeypatch):
    from meeting_crew import tool as module

    plugin = MeetStreamRecapTool(demo=True, output_dir=tmp_path)

    def broken(*args):
        raise ValueError("private transcript text")

    with monkeypatch.context() as override:
        override.setattr(module, "process_run", broken)
        with pytest.raises(RuntimeError) as caught:
            plugin.run(bot_id=BOT)
    assert "private transcript text" not in str(caught.value)
    assert Store(tmp_path).status(BOT)[1] == "failed"
    assert json.loads(plugin.run(bot_id=BOT))["recap"]["bot_id"] == BOT


def test_busy_store_reports_retry_without_claiming_an_unrelated_job(tmp_path):
    store = Store(tmp_path)
    plugin = MeetStreamRecapTool(demo=True, output_dir=tmp_path)
    with store.own_worker(), pytest.raises(RuntimeError, match="Another worker"):
        plugin.run(bot_id=BOT)
    assert store.status(BOT) is None


@pytest.mark.live
@pytest.mark.enable_socket
def test_live_tool_against_completed_test_meeting(tmp_path):
    import os

    import httpx
    from dotenv import load_dotenv

    from meeting_crew.contracts import Recap
    from meeting_crew.source import API_URL, fetch_live

    if not os.getenv("MEETING_CREW_LIVE_TEST"):
        pytest.skip("Run make test-live to opt into provider calls")
    load_dotenv()
    bot_id = os.getenv("MEETSTREAM_TEST_BOT_ID")
    if not bot_id:
        pytest.skip("Set MEETSTREAM_TEST_BOT_ID to test a real completed meeting")
    tool = MeetStreamRecapTool(output_dir=tmp_path)
    raw = tool.run(bot_id=bot_id)
    result = json.loads(raw)
    with httpx.Client(base_url=API_URL, timeout=15, trust_env=False) as client:
        run, segments = fetch_live(client, bot_id, None, os.environ["MEETSTREAM_API_KEY"])
    folder = tmp_path / bot_id / run
    recap = Recap.model_validate_json((folder / "recap.json").read_bytes())
    assert recap.model_dump(mode="json") == result["recap"]
    assert (recap.bot_id, recap.run_id) == (bot_id, run)
    locations = {(segment.speaker, segment.timestamp) for segment in segments}
    citations = [*recap.scribe.items, *(ref for item in recap.analyst.items for ref in item.evidence)]
    assert all((ref.speaker, ref.timestamp) in locations for ref in citations)
    draft = (folder / "followup_draft.md").read_text()
    assert draft.startswith("# DRAFT") and draft == result["followup_draft"]
    original = {path.name: path.read_bytes() for path in folder.iterdir()}
    assert tool.run(bot_id=bot_id) == raw
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == original
