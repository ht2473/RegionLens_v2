"""Описание изображённого места на языке страницы и источник проверенного факта."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from django import template
from django.utils.translation import get_language

from apps.core.atlas import panorama

register = template.Library()


@lru_cache(maxsize=2)
def panoramas(language: str) -> dict[str, dict[str, Any]]:
    """Точки заданы в координатах панорамы 1200 × 560, а не экрана."""
    path = Path(__file__).resolve().parents[1] / "sights.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    return {
        code: {
            "title": item[language][0],
            "fact": item[language][1],
            "url": item["url"],
            "anchor": item["anchor"],
        }
        for code, item in records.items()
    }


@register.inclusion_tag("core/partials/_sight.html")
def sight_button(code: str, *, journey: bool = False) -> dict[str, Any]:
    """Заголовки нужны для поиска, координаты — для линзы, текст — для текущего места."""
    data = panoramas("en" if get_language() == "en" else "ru")
    sights = {code: data[code]} if code in data else {}
    if journey:
        sights.update(
            {
                key: {"title": item["title"], "anchor": item["anchor"]}
                for key, item in data.items()
                if key != code
            }
        )
    return {
        "code": code,
        "image": panorama(code) if code in data and not journey else "",
        "journey": journey,
        "sights": sights,
    }
