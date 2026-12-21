"""Pydantic models describing the data we accept from the upstream API."""

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class _Upstream(BaseModel):
    # Accept the upstream camelCase names (userId) or snake_case (user_id).
    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class Post(_Upstream):
    id: int = Field(gt=0)
    user_id: int = Field(alias="userId", gt=0)
    title: str = Field(min_length=1)
    body: str


class Comment(_Upstream):
    id: int = Field(gt=0)
    post_id: int = Field(alias="postId", gt=0)
    name: str
    email: EmailStr
    body: str


class PostWithComments(BaseModel):
    post: Post
    comments: list[Comment]
