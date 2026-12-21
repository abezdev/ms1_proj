Posts Service

Small async FastAPI service that fetches posts/comments from the public JSONPlaceholder API and validates every upstream payload with Pydantic before returning it.

Run
pip install -r requirements.txt
uvicorn app.main:app --reload

Docs at http://127.0.0.1:8000/docs. Override the upstream with UPSTREAM_BASE_URL.

Endpoint	Description
GET /health	Liveness check
GET /posts?user_id=	List posts, optionally filtered by author
GET /posts/{id}	One post
GET /posts/{id}/with-comments	Post + comments, fetched concurrently

Upstream failures map to: 404 (not found), 504 (timeout), 502 (unreachable, HTTP error, invalid JSON, or payload that fails validation).

Test
pytest -v

Tests run offline; the upstream API is mocked with httpx.MockTransport.