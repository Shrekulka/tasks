"""Датасет постов + предобработка текста. Все производные поля считаются один раз здесь (DRY)."""
from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd

from .config import Config
from .schema import DataQualityReport
from .utils import epoch_seconds


_STEPS: dict[str, "callable"] = {}
CANONICAL_STEPS = ("nfkc", "drop_format_chars", "small_caps", "casefold")   # шаги, не удаляющие содержимое


def text_step(name):
    def deco(fn):
        _STEPS[name] = fn
        return fn
    return deco


@text_step("nfkc")
def _nfkc(t, ctx):
    return unicodedata.normalize(ctx["unicode_form"], t)


@text_step("drop_format_chars")
def _drop_cf(t, ctx):
    """Невидимые символы форматирования (zero-width и т.п.) ломают дословное сравнение."""
    return "".join(c for c in t if unicodedata.category(c) != "Cf")


@text_step("small_caps")
def _small_caps(t, ctx):
    """'ᴀʀɪsᴀ' -> 'arisa': буква берётся из официального имени символа Unicode, без ручной таблицы."""
    out = []
    for c in t:
        if ord(c) > 0x7F:
            name = unicodedata.name(c, "")
            if name.startswith("LATIN LETTER SMALL CAPITAL ") and len(name.split()[-1]) == 1:
                c = name.split()[-1].lower()
        out.append(c)
    return "".join(out)


@text_step("casefold")
def _casefold(t, ctx):
    return t.casefold()


@text_step("strip_urls")
def _urls(t, ctx):
    return re.sub(r"https?://\S+|www\.\S+", " ", t)


@text_step("strip_mentions")
def _mentions(t, ctx):
    return re.sub(r"@\w+", " ", t)


@text_step("strip_hashtags")
def _hashtags(t, ctx):
    return ctx["hashtag_re"].sub(" ", t)


@text_step("strip_punct")
def _punct(t, ctx):
    return re.sub(r"[^\w\s]", " ", t)


@text_step("collapse_ws")
def _ws(t, ctx):
    return re.sub(r"\s+", " ", t).strip()


class TextNormalizer:
    """Нормализация как настраиваемая цепочка шагов (config -> preprocess.steps). Новый шаг = функция с @text_step."""

    def __init__(self, cfg: Config):
        p = cfg.section("preprocess")
        self.ctx = {"unicode_form": p.get("unicode_form", "NFKC"), "hashtag_re": re.compile(p.get("hashtag_regex", r"#\w+"))}
        default_steps = ["nfkc", "drop_format_chars", "small_caps", "casefold", "strip_urls",
                         "strip_mentions", "strip_hashtags", "strip_punct", "collapse_ws"]
        names = p["steps"] if p.get("steps") is not None else default_steps
        unknown = [n for n in names if n not in _STEPS]
        if unknown:
            raise ValueError(f"Неизвестные шаги нормализации {unknown}; доступно: {sorted(_STEPS)}")
        self.steps = [(n, _STEPS[n]) for n in names]

    def _run(self, text: str, only=None) -> str:
        t = text or ""
        for name, fn in self.steps:
            if only is None or name in only:
                t = fn(t, self.ctx)
        return t

    def normalize(self, text: str) -> str:
        return self._run(text)

    def hashtags(self, text: str) -> list[str]:
        return self.ctx["hashtag_re"].findall(self._run(text, only=CANONICAL_STEPS))

    def normalize_name(self, name: str) -> str:
        return _ws(_punct(self._run(name, only=CANONICAL_STEPS), self.ctx), self.ctx)


class Dataset:
    """Посты в канонической схеме + производные поля (clean_text, hashtags, engagement, ts)."""

    ENGAGEMENT_FIELDS = ("reactions", "comments", "shares")

    def __init__(self, posts: pd.DataFrame, quality: DataQualityReport, normalizer: TextNormalizer):
        self.posts = posts.reset_index(drop=True)
        self.quality = quality
        self.normalizer = normalizer
        self._enrich()

    @classmethod
    def build(cls, posts: pd.DataFrame, quality: DataQualityReport, cfg: Config) -> "Dataset":
        return cls(posts, quality, TextNormalizer(cfg))

    @classmethod
    def from_config(cls, cfg: Config) -> "Dataset":
        """Загружает и подготавливает dataset для вспомогательных CLI-скриптов.

        Основной Pipeline оставляет загрузку отдельной Stage, чтобы сохранить контроль
        над журналированием и критичностью каждого этапа.
        """
        from .repository import build_repository
        from .schema import SchemaMapper

        raw = build_repository(cfg).load()
        posts, quality = SchemaMapper(cfg.section("columns"), cfg.get("timezone", "UTC")).apply(raw)
        return cls.build(posts, quality, cfg)

    def _enrich(self) -> None:
        p, n = self.posts, self.normalizer
        p["ts"] = epoch_seconds(p["timestamp"])
        p["day"] = p["timestamp"].dt.strftime("%Y-%m-%d")
        p["hour"] = p["timestamp"].dt.hour
        p["second"] = p["timestamp"].dt.second
        if "text" in p:
            p["clean_text"] = p["text"].map(n.normalize)
            p["hashtags"] = p["text"].map(n.hashtags)
        eng = [f for f in self.ENGAGEMENT_FIELDS if f in p]
        if eng:
            p["engagement"] = p[eng].fillna(0).sum(axis=1)
        if "account_name" in p:
            p["account_name"] = p["account_name"].replace("", np.nan)
        names = p.groupby("account_id")["account_name"].agg(lambda s: s.dropna().mode().iloc[0] if s.notna().any() else "") \
            if "account_name" in p else pd.Series(dtype=object)
        self._names = names

    # --- запросы ---------------------------------------------------------------------------------
    def has(self, *fields: str) -> bool:
        return all(f in self.posts.columns for f in fields)

    @property
    def account_ids(self) -> pd.Index:
        return pd.Index(sorted(self.posts["account_id"].unique()), name="account_id")

    @property
    def accounts(self) -> pd.DataFrame:
        g = self.posts.groupby("account_id")
        acc = pd.DataFrame({"n_posts": g.size(), "first_post": g["timestamp"].min(), "last_post": g["timestamp"].max()})
        acc["account_name"] = self._names.reindex(acc.index).fillna("") if len(self._names) else ""
        if "account_url" in self.posts:
            acc["account_url"] = g["account_url"].agg(
                lambda values: next((value for value in values if pd.notna(value) and str(value).strip()), "")
            )
        return acc

    def display_name(self, account_id: str) -> str:
        name = self._names.get(account_id, "") if len(self._names) else ""
        return self.normalizer.normalize_name(name).title() if name else str(account_id)
