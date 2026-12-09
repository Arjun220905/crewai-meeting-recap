"""Run the repository's isolated HTTP replay check."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from meeting_crew.cli import main, start, stop


def test_replay() -> None:
    with TemporaryDirectory(prefix="meeting-crew-", dir="/tmp") as name:
        root = Path(name)
        env = os.environ | {
            "PORT": "0",
            "WEBHOOK_HOST": "127.0.0.1",
            "OUTPUT_DIR": str(root / "out"),
            "TRANSCRIPT_SOURCE": "fixture",
            "LLM_MODE": "recorded",
            "GEMINI_API_KEY": "",
            "GOOGLE_API_KEY": "",
            "MEETSTREAM_API_KEY": "",
            "MEETSTREAM_WEBHOOK_SECRET": "",
            "WEBHOOK_SECRET": "",
        }
        run_dir = root / "service"
        try:
            port = start(run_dir, env=env)
            subprocess.run(
                [sys.executable, "-m", "meeting_crew.cli", "replay"],
                cwd=root,
                env=env | {"PORT": str(port)},
                check=True,
            )
        finally:
            stop(run_dir)


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        test_replay()
    else:
        main()
