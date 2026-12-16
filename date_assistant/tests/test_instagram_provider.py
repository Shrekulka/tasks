# tests/test_instagram_provider.py


from types import SimpleNamespace

import pytest

from interfaces.instagram import InstagramError
from providers.instagram_provider import InstaloaderInstagramProvider

# ============================================================
# Имитация исключений Instaloader
# ============================================================

class ProfileNotExistsException(Exception):
    pass


class QueryReturnedNotFoundException(Exception):
    pass


class PrivateProfileNotFollowedException(Exception):
    pass


class PrivateProfileException(Exception):
    pass


class LoginRequiredException(Exception):
    pass


class TooManyRequestsException(Exception):
    pass


class ConnectionException(Exception):
    pass


# ============================================================
# Имитация публикации Instagram
# ============================================================

class FakePost:
    def __init__(
        self,
        caption: str = "",
        likes: int = 0,
        is_video: bool = False,
    ):
        self.caption = caption
        self.likes = likes
        self.is_video = is_video


# ============================================================
# Имитация профиля Instagram
# ============================================================

class FakeProfile:
    def __init__(
        self,
        username: str = "test_user",
        full_name: str = "Test User",
        biography: str = "Test biography",
        followers: int = 1000,
        followees: int = 500,
        posts: list | None = None,
        posts_error: Exception | None = None,
        events: list | None = None,
    ):
        self.username = username
        self.full_name = full_name
        self.biography = biography
        self.followers = followers
        self.followees = followees

        self.posts = posts or []
        self.posts_error = posts_error
        self.events = events

    def get_posts(self):
        for post in self.posts:

            if self.events is not None:
                self.events.append(f"fetch:{post.caption}")

            yield post

        if self.posts_error is not None:
            raise self.posts_error


# ============================================================
# Имитация instaloader.Profile.from_username()
# ============================================================

class FakeProfileAPI:
    def __init__(
        self,
        profile: FakeProfile | None = None,
        error: Exception | None = None,
    ):
        self.profile = profile
        self.error = error

        self.calls = []

    def from_username(self, context, username):
        self.calls.append((context, username))

        if self.error is not None:
            raise self.error

        return self.profile


# ============================================================
# Подготовка тестового окружения
# ============================================================

def make_provider(
    monkeypatch,
    profile: FakeProfile | None = None,
    profile_error: Exception | None = None,
    max_posts: int = 20,
    request_delay: float = 0,
):
    """
    Создать InstaloaderInstagramProvider
    с поддельной библиотекой Instaloader.
    """

    profile_api = FakeProfileAPI(
        profile=profile,
        error=profile_error,
    )

    exceptions_module = SimpleNamespace(
        ProfileNotExistsException=ProfileNotExistsException,
        QueryReturnedNotFoundException=QueryReturnedNotFoundException,
        PrivateProfileNotFollowedException=PrivateProfileNotFollowedException,
        PrivateProfileException=PrivateProfileException,
        LoginRequiredException=LoginRequiredException,
        TooManyRequestsException=TooManyRequestsException,
        ConnectionException=ConnectionException,
    )

    fake_instaloader = SimpleNamespace(
        Profile=profile_api,
        exceptions=exceptions_module,
    )

    fake_loader = SimpleNamespace(
        context=object(),
    )

    provider = InstaloaderInstagramProvider(
        max_posts=max_posts,
        request_delay=request_delay,
        loader=fake_loader,
    )

    monkeypatch.setattr(
        provider,
        "_get_instaloader",
        lambda: fake_instaloader,
    )

    return provider, fake_instaloader, profile_api


# ============================================================
# 1. Проверка конструктора
# ============================================================

@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_posts": 0},
        {"max_posts": -1},
        {"max_posts": True},
        {"max_posts": 1.5},
        {"request_delay": -0.1},
        {"request_delay": True},
        {"request_delay": "1"},
    ],
)
def test_constructor_rejects_invalid_parameters(kwargs):
    with pytest.raises(ValueError):
        InstaloaderInstagramProvider(**kwargs)


def test_constructor_accepts_valid_parameters():
    provider = InstaloaderInstagramProvider(
        max_posts=15,
        request_delay=0.5,
    )

    assert provider._max_posts == 15
    assert provider._request_delay == 0.5


# ============================================================
# 2. Получение профиля
# ============================================================

def test_fetch_profile_returns_instagram_profile(monkeypatch):
    posts = [
        FakePost(
            caption="Travel to Bali #travel #bali",
            likes=150,
        ),
        FakePost(
            caption="Beautiful day #travel",
            likes=200,
            is_video=True,
        ),
    ]

    fake_profile = FakeProfile(
        username="test_user",
        full_name="Test User",
        biography="Travel and lifestyle",
        followers=5000,
        followees=300,
        posts=posts,
    )

    provider, _, profile_api = make_provider(
        monkeypatch,
        profile=fake_profile,
    )

    result = provider.fetch_profile("test_user")

    assert result.username == "test_user"
    assert result.full_name == "Test User"
    assert result.bio == "Travel and lifestyle"

    assert result.followers_count == 5000
    assert result.following_count == 300

    assert len(result.posts) == 2

    assert result.posts[0].caption == "Travel to Bali #travel #bali"
    assert result.posts[0].likes == 150
    assert result.posts[0].post_type == "image"

    assert result.posts[1].post_type == "video"

    assert profile_api.calls[0][1] == "test_user"


# ============================================================
# 3. Проверка ограничения количества публикаций
# ============================================================

def test_fetch_profile_respects_max_posts(monkeypatch):
    events = []

    posts = [
        FakePost(caption="Post 1"),
        FakePost(caption="Post 2"),
        FakePost(caption="Post 3"),
        FakePost(caption="Post 4"),
    ]

    fake_profile = FakeProfile(
        posts=posts,
        events=events,
    )

    provider, _, _ = make_provider(
        monkeypatch,
        profile=fake_profile,
        max_posts=2,
    )

    result = provider.fetch_profile("test_user")

    assert len(result.posts) == 2

    # Третий и четвёртый посты даже не запрашивались.
    assert events == [
        "fetch:Post 1",
        "fetch:Post 2",
    ]


def test_fetch_profile_returns_empty_posts(monkeypatch):
    fake_profile = FakeProfile(posts=[])

    provider, _, _ = make_provider(
        monkeypatch,
        profile=fake_profile,
    )

    result = provider.fetch_profile("test_user")

    assert result.posts == []


# ============================================================
# 4. Проверка задержки между запросами публикаций
# ============================================================

def test_request_delay_applied_between_posts(monkeypatch):
    events = []

    posts = [
        FakePost(caption="Post 1"),
        FakePost(caption="Post 2"),
    ]

    fake_profile = FakeProfile(
        posts=posts,
        events=events,
    )

    provider, _, _ = make_provider(
        monkeypatch,
        profile=fake_profile,
        max_posts=2,
        request_delay=0.5,
    )

    def fake_sleep(delay):
        events.append(f"sleep:{delay}")

    monkeypatch.setattr(
        "providers.instagram_provider.time.sleep",
        fake_sleep,
    )

    provider.fetch_profile("test_user")

    assert events == [
        "fetch:Post 1",
        "sleep:0.5",
        "fetch:Post 2",
    ]


# ============================================================
# 5. Проверка извлечения хэштегов
# ============================================================

def test_extract_hashtags_supports_unicode_and_deduplication():
    caption = "#Travel #travel #Кошка #Путешествие #Кошка"

    result = InstaloaderInstagramProvider._extract_hashtags(caption)

    assert result == [
        "travel",
        "кошка",
        "путешествие",
    ]


def test_extract_hashtags_returns_empty_list():
    result = InstaloaderInstagramProvider._extract_hashtags(
        "No hashtags here"
    )

    assert result == []


# ============================================================
# 6. Обработка ошибок получения профиля
# ============================================================

@pytest.mark.parametrize(
    ("error", "expected_error_type"),
    [
        (ProfileNotExistsException(), "not_found"),
        (QueryReturnedNotFoundException(), "not_found"),
        (PrivateProfileNotFollowedException(), "private"),
        (PrivateProfileException(), "private"),
        (LoginRequiredException(), "authentication_required"),
        (TooManyRequestsException(), "rate_limited"),
        (ConnectionException(), "connection"),
    ],
)
def test_profile_errors_are_classified(
    monkeypatch,
    error,
    expected_error_type,
):
    provider, _, _ = make_provider(
        monkeypatch,
        profile_error=error,
    )

    with pytest.raises(InstagramError) as exc_info:
        provider.fetch_profile("test_user")

    assert exc_info.value.error_type == expected_error_type
    assert exc_info.value.username == "test_user"


def test_unknown_profile_error_has_correct_error_type(monkeypatch):
    provider, _, _ = make_provider(
        monkeypatch,
        profile_error=RuntimeError("Unexpected error"),
    )

    with pytest.raises(InstagramError) as exc_info:
        provider.fetch_profile("test_user")

    assert exc_info.value.error_type == "profile_fetch_failed"


# ============================================================
# 7. Обработка ошибок получения публикаций
# ============================================================

def test_rate_limit_during_posts_fetch_is_classified(monkeypatch):
    fake_profile = FakeProfile(
        posts_error=TooManyRequestsException("Rate limit"),
    )

    provider, _, _ = make_provider(
        monkeypatch,
        profile=fake_profile,
    )

    with pytest.raises(InstagramError) as exc_info:
        provider.fetch_profile("test_user")

    assert exc_info.value.error_type == "rate_limited"


def test_unknown_posts_error_has_correct_error_type(monkeypatch):
    fake_profile = FakeProfile(
        posts_error=RuntimeError("Unexpected posts error"),
    )

    provider, _, _ = make_provider(
        monkeypatch,
        profile=fake_profile,
    )

    with pytest.raises(InstagramError) as exc_info:
        provider.fetch_profile("test_user")

    assert exc_info.value.error_type == "posts_fetch_failed"


# ============================================================
# 8. Проверка некорректного username
# ============================================================

@pytest.mark.parametrize(
    "username",
    [
        "",
        " ",
        "   ",
    ],
)
def test_fetch_profile_rejects_empty_username(monkeypatch, username):
    provider, _, profile_api = make_provider(monkeypatch)

    with pytest.raises(InstagramError) as exc_info:
        provider.fetch_profile(username)

    assert exc_info.value.error_type == "invalid_username"
    assert profile_api.calls == []
