"""Async client for the upstream API (JSONPlaceholder).

Every failure mode is translated into a ClientError subclass carrying the
HTTP status our own service should answer with.
"""

import logging
from typing import TypeVar

import httpx
from pydantic import TypeAdapter, ValidationError

from ms1_fastapi.models import Comment, Post

log = logging.getLogger(__name__)
T = TypeVar("T")


class ClientError(Exception):
    status_code = 502
    detail = "Upstream API error"

    def __init__(self, detail: str | None = None) -> None:
        if detail:
            self.detail = detail
        super().__init__(self.detail)


class NotFound(ClientError):
    status_code = 404
    detail = "Resource not found"


class UpstreamTimeout(ClientError):
    status_code = 504
    detail = "Upstream API timed out"


class BadUpstream(ClientError):
    status_code = 502


_POST = TypeAdapter(Post)
_POSTS = TypeAdapter(list[Post])
_COMMENTS = TypeAdapter(list[Comment])


class PostsClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def get_post(self, post_id: int) -> Post:
        data = await self._get_json(f"/posts/{post_id}")
        return self._validate(_POST, data)

    async def list_posts(self, user_id: int | None = None) -> list[Post]:
        params = {"userId": user_id} if user_id is not None else {}
        data = await self._get_json("/posts", params)
        return self._validate(_POSTS, data)

    async def get_comments(self, post_id: int) -> list[Comment]:
        data = await self._get_json(f"/posts/{post_id}/comments")
        return self._validate(_COMMENTS, data)

    async def _get_json(self, path: str, params: dict | None = None) -> object:
        try:
            resp = await self._http.get(path, params=params)
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout() from exc
        except httpx.HTTPError as exc:
            raise BadUpstream("Could not reach upstream API") from exc

        if resp.status_code == 404:
            raise NotFound()
        if resp.is_error:
            raise BadUpstream(f"Upstream API returned HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise BadUpstream("Upstream API returned invalid JSON") from exc

    @staticmethod
    def _validate(adapter: TypeAdapter[T], data: object) -> T:
        try:
            return adapter.validate_python(data)
        except ValidationError as exc:
            log.warning("Upstream payload failed validation: %s", exc)
            raise BadUpstream("Upstream API returned data in an unexpected shape") from exc
