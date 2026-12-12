from typing import Annotated

from fastmcp.server.dependencies import get_context
from pydantic import Field

from .api import Spotify

READ = {"readOnlyHint": True}
ADD = {"readOnlyHint": False, "destructiveHint": False}
CHANGE = {"readOnlyHint": False, "destructiveHint": True}

SpotifyID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9]+$")]
Market = Annotated[str, Field(pattern=r"^[A-Z]{2}$", description="ISO country code, e.g. SE")]
NonEmpty = Annotated[str, Field(pattern=r"\S")]
Limit = Annotated[int, Field(ge=1, le=50)]
Index = Annotated[int, Field(ge=0)]
Playable = Annotated[str, Field(pattern=r"^spotify:(track|episode):[a-zA-Z0-9]+$")]


def spotify() -> Spotify:
    return get_context().lifespan_context["spotify"]
