# models/fixtures.py

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)


class InstagramPostFixture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, )

    caption: str = ""

    hashtags: list[str] = Field(default_factory=list)

    likes: int = Field(default=0, ge=0, )

    post_type: str = "image"


class InstagramProfileFixture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, )

    username: str | None = None

    full_name: str = ""

    bio: str = ""

    followers_count: int = Field(default=0, ge=0, )

    following_count: int = Field(default=0, ge=0, )

    posts: list[InstagramPostFixture] = Field(default_factory=list)
