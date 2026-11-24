import asyncio
import logging
import os
import re
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated

import httpx2
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel

from . import __version__
from .auth import bgg_login
from .cache import default_cache_file, load_cache, save_cache
from .failures import configure_failure_recording
from .formats import (
    MEDIA_TYPES,
    NotAcceptableError,
    OutputFormat,
    format_output,
    negotiate_format,
)
from .models.boardgame import BGGGame
from .models.recommendation import Recommendation, RecommendationRequest
from .providers import BggGameNotFoundError, BggProvider, BggUserNotFoundError
from .recommender import recommend


async def _authenticate(bgg: BggProvider) -> None:
    """Authenticate the provider with BGG_API_KEY, or BGG_USER and BGG_PASSWORD."""
    try:
        # Password login is blocking, so it is run outside the event loop
        await asyncio.to_thread(bgg_login, bgg, api_key=os.environ.get('BGG_API_KEY'),
                                user=os.environ.get('BGG_USER'), password=os.environ.get('BGG_PASSWORD'))
    except ValueError as error:
        raise RuntimeError(f"Invalid BGG_API_KEY, BGG_USER and BGG_PASSWORD configuration: {error}") from error


def _configure_logging() -> None:
    """Show carton logs, as uvicorn only configures its own loggers. CARTON_LOG_LEVEL sets the level.

    Nothing is done if logging was already configured, e.g. with uvicorn --log-config.
    """
    logger = logging.getLogger('carton')
    if logger.handlers or logging.getLogger().handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(levelname)s:     %(name)s - %(message)s'))
    logger.addHandler(handler)
    logger.setLevel(os.environ.get('CARTON_LOG_LEVEL', 'INFO').upper())


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # A single provider is shared by all requests, so they reuse its connection pool and cache
    _configure_logging()
    configure_failure_recording()
    cache_file = default_cache_file()
    cache = load_cache(cache_file)
    async with BggProvider(return_cache=cache) as bgg:
        await _authenticate(bgg)
        app.state.bgg = bgg
        try:
            yield
        finally:
            save_cache(cache, cache_file)


# Run with: uvicorn carton.api:app
# Every endpoint should have an equivalent CLI command, see docs/adr/0002-cli-and-api-parity.md
app = FastAPI(title="Carton", version=__version__, lifespan=lifespan)


def get_bgg(request: Request) -> BggProvider:
    return request.app.state.bgg


@contextmanager
def _bgg_errors(logger: logging.Logger, what: str) -> Generator[None]:
    """Map errors requesting BGG to HTTP errors, 'what' describes the requested data."""
    try:
        yield
    except BggUserNotFoundError as error:
        raise HTTPException(status_code=404, detail=f"BoardGameGeek user '{error}' not found")
    except BggGameNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except TimeoutError:
        raise HTTPException(status_code=504, detail="BoardGameGeek kept the request queued, try again later")
    except httpx2.HTTPError as error:
        logger.error(f"Error obtaining {what} from BoardGameGeek: {error}")
        raise HTTPException(status_code=502, detail=f"Error obtaining the {what} from BoardGameGeek")


def get_output_format(request: Request,
                      output_format: Annotated[OutputFormat | None, Query(
                          alias='format', description="Output format, overrides the Accept header")] = None
                      ) -> OutputFormat:
    """Choose the output format from the 'format' query parameter, or else the Accept header."""
    if output_format is not None:
        return output_format
    try:
        return negotiate_format(request.headers.get('accept'))
    except NotAcceptableError as error:
        raise HTTPException(status_code=406, detail=f"{error}, use one of: {', '.join(MEDIA_TYPES.values())}")


# Documents the CSV alternative to the JSON response model
_FORMAT_RESPONSES: dict[int | str, dict] = {
    200: {'content': {MEDIA_TYPES['csv']: {'schema': {'type': 'string'}}}},
    406: {'description': "None of the output formats is acceptable"},
}


def _output_response[M: BaseModel](items: list[M], item_type: type[M], output_format: OutputFormat,
                                   filename: str) -> Response:
    """Write the result in the output format, CSV is returned as a file to download."""
    # The response depends on the Accept header, so caches must not mix formats
    headers = {'Vary': 'Accept'}
    if output_format == 'csv':
        filename = re.sub(r'[^\w.-]', '_', filename, flags=re.ASCII)
        headers['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
    return Response(format_output(items, item_type, output_format), media_type=MEDIA_TYPES[output_format],
                    headers=headers)


# TUNE: Instead of list of BGGGame this should return a list of BoardGames
@app.get("/users/{username}/collection", response_model=list[BGGGame], responses=_FORMAT_RESPONSES)
async def user_collection(username: str, bgg: Annotated[BggProvider, Depends(get_bgg)],
                          output_format: Annotated[OutputFormat, Depends(get_output_format)]) -> Response:
    """Return all games and expansions owned by a BoardGameGeek user, as JSON or CSV."""
    with _bgg_errors(logging.getLogger('carton.api.user_collection'), 'collection'):
        games = await bgg.user_collection(username)
    return _output_response(games, BGGGame, output_format, f"{username}-collection")


@app.post("/recommend", response_model=list[Recommendation], responses=_FORMAT_RESPONSES)
async def recommend_games(request: RecommendationRequest,
                          bgg: Annotated[BggProvider, Depends(get_bgg)],
                          output_format: Annotated[OutputFormat, Depends(get_output_format)]) -> Response:
    """Return the best games to play from a list of BoardGameGeek ids, best first, as JSON or CSV.

    Games that can't be played with the number of players or in the time, and
    expansions, are not returned.
    """
    with _bgg_errors(logging.getLogger('carton.api.recommend'), 'games'):
        games = await bgg.boardgames_by_id(request.games)
    recommendations = recommend(games, request, limit=request.limit)
    return _output_response(recommendations, Recommendation, output_format, "recommendations")
