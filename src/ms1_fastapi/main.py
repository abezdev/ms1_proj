"""FastAPI service that fetches posts from a public API and validates them."""

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.responses import JSONResponse

from ms1_fastapi.client import ClientError, PostsClient
from ms1_fastapi.models import Post, PostWithComments

UPSTREAM_BASE_URL = os.getenv("UPSTREAM_BASE_URL", "https://jsonplaceholder.typicode.com")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One shared connection pool for the whole process.
    async with httpx.AsyncClient(
        base_url=UPSTREAM_BASE_URL, timeout=httpx.Timeout(10.0)
    ) as http:
        app.state.http = http
        yield


app = FastAPI(title="Posts Service", lifespan=lifespan)


def get_posts_client(request: Request) -> PostsClient:
    return PostsClient(request.app.state.http)


Client = Annotated[PostsClient, Depends(get_posts_client)]
PostId = Annotated[int, Path(gt=0, description="Upstream post id")]


@app.exception_handler(ClientError)
async def client_error_handler(_: Request, exc: ClientError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/posts", response_model=list[Post], response_model_by_alias=False)
async def list_posts(
    client: Client, user_id: Annotated[int | None, Query(gt=0)] = None
) -> list[Post]:
    return await client.list_posts(user_id)


@app.get("/posts/{post_id}", response_model=Post, response_model_by_alias=False)
async def get_post(post_id: PostId, client: Client) -> Post:
    return await client.get_post(post_id)


@app.get(
    "/posts/{post_id}/with-comments",
    response_model=PostWithComments,
    response_model_by_alias=False,
)
async def get_post_with_comments(post_id: PostId, client: Client) -> PostWithComments:
    # The two upstream calls are independent, so run them concurrently.
    # return_exceptions=True lets both finish, so nothing is left running
    # in the background if one fails.
    post, comments = await asyncio.gather(
        client.get_post(post_id), client.get_comments(post_id), return_exceptions=True
    )
    for result in (post, comments):  # post errors (e.g. 404) take priority
        if isinstance(result, BaseException):
            raise result
    return PostWithComments(post=post, comments=comments)
