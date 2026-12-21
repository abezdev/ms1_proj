"""Tests run fully offline: the upstream API is replaced by httpx.MockTransport."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from ms1_fastapi.client import PostsClient
from ms1_fastapi.main import app, get_posts_client
from ms1_fastapi.models import Comment, Post

POST_1 = {"userId": 1, "id": 1, "title": "hello world", "body": "first post"}
POST_2 = {"userId": 2, "id": 2, "title": "second", "body": "another post"}
COMMENT_1 = {"postId": 1, "id": 1, "name": "nice", "email": "ana@mail.org", "body": "great"}


@asynccontextmanager
async def app_client(handler):
    """Yield a test client for our app whose upstream calls go to `handler`."""
    upstream = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://upstream.test"
    )
    app.dependency_overrides[get_posts_client] = lambda: PostsClient(upstream)
    try:
        async with upstream, AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def json_handler(payload, status=200):
    return lambda request: httpx.Response(status, json=payload)


# --- endpoints -------------------------------------------------------------


async def test_health():
    async with app_client(json_handler({})) as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_get_post_returns_validated_post_in_snake_case():
    async with app_client(json_handler(POST_1)) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 200
    assert resp.json() == {"id": 1, "user_id": 1, "title": "hello world", "body": "first post"}


async def test_get_post_not_found_maps_to_404():
    async with app_client(json_handler({}, status=404)) as client:
        resp = await client.get("/posts/999")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Resource not found"}


async def test_upstream_500_maps_to_502():
    async with app_client(json_handler({}, status=500)) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 502
    assert "500" in resp.json()["detail"]


async def test_upstream_timeout_maps_to_504():
    def handler(request):
        raise httpx.ReadTimeout("too slow", request=request)

    async with app_client(handler) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 504


async def test_upstream_unreachable_maps_to_502():
    def handler(request):
        raise httpx.ConnectError("no route", request=request)

    async with app_client(handler) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 502


async def test_upstream_payload_failing_validation_maps_to_502():
    bad = {"userId": 1, "id": 1, "body": "title is missing"}
    async with app_client(json_handler(bad)) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 502
    assert "unexpected shape" in resp.json()["detail"]


async def test_upstream_invalid_json_maps_to_502():
    handler = lambda request: httpx.Response(200, content=b"<html>not json</html>")
    async with app_client(handler) as client:
        resp = await client.get("/posts/1")
    assert resp.status_code == 502
    assert "invalid JSON" in resp.json()["detail"]


async def test_non_positive_post_id_is_rejected_without_calling_upstream():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=POST_1)

    async with app_client(handler) as client:
        resp = await client.get("/posts/0")
    assert resp.status_code == 422
    assert calls == []


async def test_list_posts_forwards_user_id_filter():
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=[POST_2])

    async with app_client(handler) as client:
        resp = await client.get("/posts", params={"user_id": 2})
    assert resp.status_code == 200
    assert seen["params"] == {"userId": "2"}
    assert [p["id"] for p in resp.json()] == [2]


async def test_list_posts_fails_if_any_item_is_invalid():
    payload = [POST_1, {**POST_2, "id": -5}]
    async with app_client(json_handler(payload)) as client:
        resp = await client.get("/posts")
    assert resp.status_code == 502


async def test_list_posts_rejects_bad_query_param():
    async with app_client(json_handler([])) as client:
        resp = await client.get("/posts", params={"user_id": 0})
    assert resp.status_code == 422


async def test_with_comments_combines_post_and_comments():
    def handler(request):
        if request.url.path == "/posts/1":
            return httpx.Response(200, json=POST_1)
        if request.url.path == "/posts/1/comments":
            return httpx.Response(200, json=[COMMENT_1])
        return httpx.Response(404, json={})

    async with app_client(handler) as client:
        resp = await client.get("/posts/1/with-comments")
    body = resp.json()
    assert resp.status_code == 200
    assert body["post"]["title"] == "hello world"
    assert body["comments"] == [
        {"id": 1, "post_id": 1, "name": "nice", "email": "ana@mail.org", "body": "great"}
    ]


async def test_with_comments_makes_upstream_calls_concurrently():
    in_flight = peak = 0

    async def handler(request):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.05)
        in_flight -= 1
        if request.url.path.endswith("/comments"):
            return httpx.Response(200, json=[COMMENT_1])
        return httpx.Response(200, json=POST_1)

    async with app_client(handler) as client:
        resp = await client.get("/posts/1/with-comments")
    assert resp.status_code == 200
    assert peak == 2  # both requests were in flight at the same time


async def test_with_comments_missing_post_returns_404():
    def handler(request):
        if request.url.path.endswith("/comments"):
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={})

    async with app_client(handler) as client:
        resp = await client.get("/posts/999/with-comments")
    assert resp.status_code == 404


# --- Pydantic models -------------------------------------------------------


def test_post_accepts_camel_case_and_strips_whitespace():
    post = Post.model_validate({**POST_1, "title": "  padded  "})
    assert post.user_id == 1
    assert post.title == "padded"


@pytest.mark.parametrize(
    "override",
    [
        {"title": "   "},      # blank after stripping
        {"id": 0},             # must be positive
        {"userId": "abc"},     # wrong type
    ],
)
def test_post_rejects_invalid_values(override):
    with pytest.raises(ValidationError):
        Post.model_validate({**POST_1, **override})


def test_comment_rejects_invalid_email():
    with pytest.raises(ValidationError):
        Comment.model_validate({**COMMENT_1, "email": "not-an-email"})
