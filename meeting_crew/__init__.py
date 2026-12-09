"""MeetStream's post-call recap tool for CrewAI agents."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from meeting_crew.tool import MeetStreamRecapTool

__all__ = ["MeetStreamRecapTool"]


def __getattr__(name: str) -> Any:
    if name == "MeetStreamRecapTool":
        from meeting_crew.tool import MeetStreamRecapTool

        return MeetStreamRecapTool
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
