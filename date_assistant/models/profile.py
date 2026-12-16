# models/profile.py

from collections import Counter
from dataclasses import dataclass, field


@dataclass
class InstagramPost:
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    likes: int = 0
    post_type: str = "image"

    def get_all_text(self) -> str:
        tags = " ".join(
            f"#{tag}" for tag in self.hashtags
        )
        return f"{self.caption} {tags}".strip()


@dataclass
class InstagramProfile:
    username: str
    full_name: str = ""
    bio: str = ""
    posts: list[InstagramPost] = field(default_factory=list)
    followers_count: int = 0
    following_count: int = 0

    @property
    def hashtags_used(self) -> list[str]:
        counter = Counter(
            tag.lower().lstrip("#")
            for post in self.posts
            for tag in post.hashtags
            if tag.strip()
        )
        return [
            tag for tag, _ in counter.most_common(30)
        ]

    def get_text_for_analysis(
        self,
        *,
        max_posts: int = 15,
        max_chars_per_post: int = 200,
        max_hashtags: int = 20,
    ) -> str:
        sections = []

        if self.bio:
            sections.append(f"БИО: {self.bio}")

        hashtags = self.hashtags_used[:max_hashtags]
        if hashtags:
            sections.append(
                f"ХЭШТЕГИ: {', '.join(hashtags)}"
            )

        post_texts = []

        for index, post in enumerate(
            self.posts[:max_posts], start=1
        ):
            content = post.get_all_text()

            if not content:
                continue

            truncated = content[:max_chars_per_post]

            if len(content) > max_chars_per_post:
                truncated += "..."

            post_texts.append(
                f"Пост {index}: {truncated}"
            )

        if post_texts:
            sections.append(
                "ПОСТЫ:\n" + "\n".join(post_texts)
            )

        return "\n\n".join(sections)
