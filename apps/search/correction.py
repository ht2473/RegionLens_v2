"""Исправление написаний по словарю показателей, терминов и территорий."""

from __future__ import annotations

import re
from collections import defaultdict
from functools import lru_cache

from apps.search.index import catalog_index, glossary_index, series_index, synonyms
from apps.search.text import STOP_WORDS, normalize, one_typo, stem, words
from apps.userdata.matching import matcher

_TOKEN = re.compile(r"[a-zа-я]+")
_CASE_BOUNDARY = re.compile(r"(?<=[а-яё])(?=[А-ЯЁ][а-яё])")
_LETTERS = re.compile(r"\b(?:[a-zа-я]\s+){2,}[a-zа-я]\b")
_REPEATED = re.compile(r"(.)\1+")
_HOMOGLYPHS = str.maketrans("abcehkmoptxy", "авсенкмортху")
_LAYOUT = str.maketrans("qwertyuiop[]asdfghjkl;'zxcvbnm,.`", "йцукенгшщзхъфывапролджэячсмитьбюе")
_LATIN = re.compile(r"[a-z]+")
_CYRILLIC = re.compile(r"[а-я]+")
_DEFINE_TYPO = re.compile(r"\bчто\s+таке\b")
_TWO_EDITS_MIN = 6
_SPELL_MIN = 5
_COMPACT_MIN = 8
_COMPACT_MAX = 40


class Lexicon:
    """Словарь исходных слов и написаний без пробелов."""

    def __init__(self, names: set[str], forms: set[str]) -> None:
        self.phrases = {
            "".join(parts): " ".join(parts)
            for name in sorted(names)
            if len(parts := words(name)) > 1
        }
        self.place_words = {part for name in names for part in words(name)}
        self.place_stems = {stem(part) for part in self.place_words}
        self.forms = forms | self.place_words | STOP_WORDS
        self.by_length: dict[int, list[str]] = defaultdict(list)
        for form in sorted(self.forms):
            if form.isalpha() and len(form) >= _SPELL_MIN - 1:
                self.by_length[len(form)].append(form)

    @lru_cache(maxsize=4096)  # noqa: B019 - словарь заменяется только при обновлении каталога
    def spelling(self, token: str, *, complete: bool) -> str:  # noqa: PLR0911 - виды написаний
        """Однозначное исправление слова или первоначальное написание."""
        # Поиск мест сам распознаёт падежи. Не превращаем «в Татарстане» в «в татарстан».
        if token in self.forms or (
            token.endswith("е")
            and (token[:-1] in self.place_words or stem(token) in self.place_stems)
        ):
            return token
        if _LATIN.search(token) and _CYRILLIC.search(token):
            mixed = token.translate(_HOMOGLYPHS)
            if mixed in self.forms:
                return mixed
        if token in self.phrases:
            return self.phrases[token]
        if _COMPACT_MIN <= len(token) <= _COMPACT_MAX:
            split = self.split(token)
            if split:
                return split
        if not complete or len(token) < _SPELL_MIN:
            return token
        shortened = _REPEATED.sub(r"\1", token)
        if shortened != token and shortened in self.forms:
            return shortened
        candidates = [
            word
            for size in range(len(token) - 1, len(token) + 2)
            for word in self.by_length.get(size, ())
            if one_typo(token, word)
        ]
        if candidates and len({stem(word) for word in candidates}) == 1:
            return candidates[0]
        if not candidates and len(token) >= _TWO_EDITS_MIN:
            near = self.two_edits(token)
            if near:
                return near
        return token

    def split(self, token: str) -> str:
        """Разделить склеенные слова при единственном разбиении."""
        parts = set()
        for index in range(4, len(token) - 3):
            left, rest = token[:index], token[index:]
            if left not in self.forms:
                continue
            if rest in self.forms:
                parts.add(f"{left} {rest}")
            if rest.startswith("в") and rest[1:] in self.forms:
                parts.add(f"{left} в {rest[1:]}")
            for cut in range(4, len(rest) - 3):
                middle, right = rest[:cut], rest[cut:]
                if middle in self.forms and (
                    right in self.forms or stem(right) in self.place_stems
                ):
                    parts.add(f"{left} {middle} {right}")
        return next(iter(parts)) if len(parts) == 1 else ""

    def two_edits(self, token: str) -> str:
        """Восстановить до двух пропущенных букв при однозначном совпадении."""
        # Отдельный перебор пропусков сохраняет порядок и крайние буквы слова.
        candidates = []
        for word in self.by_length.get(len(token) + 2, ()):
            if word[0] == token[0] and word[-1] == token[-1]:
                letters = iter(word)
                if all(char in letters for char in token):
                    candidates.append(word)
        return candidates[0] if candidates and len({stem(word) for word in candidates}) == 1 else ""


def lexicon() -> Lexicon:
    """Взять словарь для текущих версий каталога и справки."""
    from apps.catalog.selectors import series_options_version
    from apps.content.selectors import content_stamp

    return _lexicon(series_options_version(), content_stamp()[0])


@lru_cache(maxsize=2)
def _lexicon(version: str, stamp: str) -> Lexicon:  # noqa: ARG001 - версия и дата служат ключами кэша
    places = matcher()
    names = set(places.exact) | set(places.capitals) | set(places.short) | set(places.ambiguous)
    names.update(alias for names in synonyms().get("places", {}).values() for alias in names)
    forms = catalog_index().forms | series_index().forms | glossary_index().forms
    forms.update(synonyms().get("query_words", []))
    forms.update(
        words("такое медиана динамика динамики сравнить корреляция вычисляется рассчитывается")
    )
    return Lexicon(names, forms)


def correct(text: str, *, autocomplete: bool = False) -> str:
    """Сохранить знаки, числа и точные слова при исправлении запроса."""
    text = normalize(_CASE_BOUNDARY.sub(" ", text))
    dictionary = lexicon()
    text = _DEFINE_TYPO.sub("что такое", text)
    tokens = list(_TOKEN.finditer(text))
    latin = [match.group() for match in tokens if _LATIN.fullmatch(match.group())]
    if latin and len(latin) == len(tokens):
        translated = {token: token.translate(_LAYOUT) for token in latin}
        if not any(token in dictionary.forms for token in latin) and all(
            len(token) >= _SPELL_MIN for token in latin
        ):
            fixed = {
                token: dictionary.spelling(value, complete=not autocomplete)
                for token, value in translated.items()
            }
            if any(value in dictionary.forms for value in translated.values()) and all(
                value in dictionary.forms for value in fixed.values()
            ):
                return _TOKEN.sub(lambda match: fixed[match.group()], text)

    def join(match: re.Match[str]) -> str:
        merged = "".join(match.group().split())
        return merged if merged in dictionary.forms else match.group()

    text = _LETTERS.sub(join, text)
    return _TOKEN.sub(
        lambda match: dictionary.spelling(
            match.group(), complete=not autocomplete or match.end() != len(text)
        ),
        text,
    )


def repair(query: str) -> str:
    """Нормализовать ввод для поиска в каталогах."""
    return correct(query)
