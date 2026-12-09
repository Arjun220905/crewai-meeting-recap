"""Build both distributions and verify the wheel as a CrewAI user would install it."""

import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory


def check_archives(root: Path, dist: Path) -> Path:
    (wheel,) = dist.glob("*.whl")
    (sdist,) = dist.glob("*.tar.gz")
    package = root / "meeting_crew"
    fixtures = package / "fixtures"
    detail = json.loads((fixtures / "bot_detail.json").read_text())
    transcript_name = f"transcript-{detail['bot_details']['transcript_id']}.json"
    modules = (
        "__init__",
        "__main__",
        "cli",
        "contracts",
        "pipeline",
        "privacy",
        "processing",
        "replay",
        "resources",
        "server",
        "source",
        "store",
        "tool",
    )
    payload = {f"meeting_crew/{name}.py": (package / f"{name}.py").read_bytes() for name in modules}
    for name in ("webhook.json", "bot_detail.json", "crew_responses.json", transcript_name):
        path = fixtures / name
        payload[path.relative_to(root).as_posix()] = path.read_bytes()

    with zipfile.ZipFile(wheel) as archive:
        dist_info = "-".join(wheel.name.split("-")[:2]) + ".dist-info/"
        metadata = {dist_info + name for name in ("METADATA", "WHEEL", "RECORD", "entry_points.txt")}
        assert set(archive.namelist()) == set(payload) | metadata, archive.namelist()
        assert all(archive.read(name) == data for name, data in payload.items())

    with tarfile.open(sdist, "r:gz") as archive:
        prefix = sdist.name.removesuffix(".tar.gz") + "/"
        files = {member.name.removeprefix(prefix) for member in archive.getmembers() if member.isfile()}
        expected_files = set(payload) | {"pyproject.toml", "PKG-INFO", "README.md", "QUICKSTART.md"}
        assert files - {".gitignore"} == expected_files, sorted(files ^ expected_files)
        assert not any(member.issym() or member.islnk() for member in archive.getmembers())
        for name, expected in payload.items():
            data = archive.extractfile(prefix + name)
            assert data is not None and data.read() == expected, name
    print("Verified wheel and sdist contents against production code and the four demo fixtures.", flush=True)
    return wheel


def check_installed() -> None:
    from crewai import Agent

    import meeting_crew
    from meeting_crew import MeetStreamRecapTool
    from meeting_crew.pipeline import RecordedLLM
    from meeting_crew.resources import FIXTURES

    assert Path(meeting_crew.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    event = json.loads((FIXTURES / "webhook.json").read_text())
    plugin = MeetStreamRecapTool(demo=True, output_dir=Path("tool-output"))
    host = Agent(
        role="Reviewer",
        goal="Review the meeting recap",
        backstory="You review meeting notes and drafts.",
        llm=RecordedLLM(FIXTURES / "crew_responses.json"),
        tools=[plugin],
    )
    assert host.tools
    tool = host.tools[0].to_structured_tool()
    arguments = {"bot_id": event["bot_id"]}
    result = json.loads(tool.invoke(arguments))
    (recap_path,) = Path("tool-output").glob("*/*/recap.json")
    draft_path = recap_path.with_name("followup_draft.md")
    original = recap_path.read_bytes(), draft_path.read_bytes()
    assert json.loads(original[0]) == result["recap"]
    assert original[1].decode() == result["followup_draft"]
    assert len(result["recap"]["scribe"]["decisions"]) == 2
    assert len(result["recap"]["scribe"]["action_items"]) == 3
    assert result["followup_draft"].startswith("# DRAFT")
    assert json.loads(tool.invoke(arguments)) == result
    assert (recap_path.read_bytes(), draft_path.read_bytes()) == original
    print("Verified installed CrewAI tool, recap, draft, and repeat invocation.", flush=True)

    cli = str(Path(sys.executable).with_name("crewai-meeting-recap"))
    with Path(".env").open("x", encoding="utf-8") as config:
        config.write("WEBHOOK_HOST=127.0.0.1\nPORT=0\nOUTPUT_DIR=webhook-output\n")
    try:
        subprocess.run([cli, "start"], check=True)
        replay = subprocess.check_output([cli, "replay"], text=True)
        assert "First delivery 202" in replay and "Replay 200" in replay, replay
        (output,) = Path("webhook-output").glob("*/*/recap.json")
        assert output.with_name("followup_draft.md").is_file()
        print(replay, end="", flush=True)
    finally:
        subprocess.run([cli, "stop"], check=True)


def main() -> None:
    if sys.argv[1:] == ["--installed"]:
        check_installed()
        return
    executable = shutil.which(os.environ.get("UV", "uv"))
    if executable is None:
        raise SystemExit("Install uv or set UV to the uv executable.")
    uv = str(Path(executable).resolve())
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="recap-package-", dir="/tmp") as name:
        scratch = Path(name)
        subprocess.run([uv, "build", "--out-dir", str(scratch / "dist")], cwd=root, check=True)
        wheel = check_archives(root, scratch / "dist")
        constraints = scratch / "constraints.txt"
        subprocess.run(
            [
                uv,
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--no-hashes",
                "-q",
                "-o",
                str(constraints),
            ],
            cwd=root,
            check=True,
        )
        venv = scratch / "venv"
        python = venv / "bin" / "python"
        subprocess.run([uv, "venv", "--python", sys.executable, str(venv)], cwd=scratch, check=True)
        subprocess.run(
            [uv, "pip", "install", "--python", str(python), "-c", str(constraints), str(wheel)],
            cwd=scratch,
            check=True,
        )
        runtime_env = os.environ | {
            "CREWAI_DISABLE_TELEMETRY": "true",
            "CREWAI_DISABLE_TRACKING": "true",
            "CREWAI_DISABLE_VERSION_CHECK": "true",
            "CREWAI_TRACING_ENABLED": "false",
            "OTEL_SDK_DISABLED": "true",
        }
        for key in (
            "TRANSCRIPT_SOURCE",
            "LLM_MODE",
            "PORT",
            "OUTPUT_DIR",
            "WEBHOOK_HOST",
            "MEETSTREAM_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "MEETSTREAM_WEBHOOK_SECRET",
            "WEBHOOK_SECRET",
        ):
            runtime_env.pop(key, None)
        subprocess.run(
            [str(python), "-I", str(Path(__file__).resolve()), "--installed"],
            cwd=scratch,
            check=True,
            env=runtime_env,
        )


if __name__ == "__main__":
    main()
