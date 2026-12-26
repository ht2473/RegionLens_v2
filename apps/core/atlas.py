"""Маршрут по панорамам витрины. Адреса и названия субъектов берутся с живой карты."""

from __future__ import annotations

from typing import Any

from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.templatetags.formatting import ru_number
from apps.warehouse.queries import FeaturedSeries, ranked_years, ranking_table

# В начале маршрута чередуются города и природные ландшафты. Если сюжет
# за пределами административного центра, у него собственная подпись.
PANORAMAS = {
    "RU-TA": _("Казань"),
    "RU-PRI": _("Владивосток"),
    "RU-PSK": _("Псков"),
    "RU-KAM": _("Камчатка"),
    "RU-KR": _("Кижи"),
    "RU-NIZ": _("Нижний Новгород"),
    "RU-SPE": _("Санкт-Петербург"),
    "RU-KGD": _("Калининград"),
    "RU-YAR": _("Ярославль"),
    "RU-DA": _("Дагестан"),
    "RU-MUR": _("Мурманск"),
    "RU-SA": _("Якутия"),
    "RU-KDA": _("Сочи"),
    "RU-VGG": _("Волгоград"),
    "RU-KYA": _("Красноярск"),
    "RU-MOS": _("Коломна"),
    "RU-VLA": _("Покров на Нерли"),
    "RU-LIP": _("Воргол"),
    "RU-LEN": _("Выборг"),
    "RU-KO": _("Маньпупунёр"),
    "RU-NEN": _("Тундра"),
    "RU-AD": _("Лаго-Наки"),
    "RU-CR": _("Ласточкино гнездо"),
    "RU-IN": _("Эрзи"),
    "RU-KB": _("Эльбрус"),
    "RU-KC": _("Домбай"),
    "RU-SE": _("Даргавс"),
    "RU-STA": _("Кисловодск"),
    "RU-BA": _("Торатау"),
    "RU-PNZ": _("Тарханы"),
    "RU-PER": _("Усьва"),
    "RU-CHE": _("Таганай"),
    "RU-AL": _("Катунь"),
    "RU-ALT": _("Белокуриха"),
    "RU-KK": _("Хакасия"),
    "RU-IRK": _("Байкал"),
    "RU-KEM": _("Шерегеш"),
    "RU-BU": _("Иволгинская долина"),
    "RU-ZAB": _("Чарские пески"),
    "RU-SAK": _("Анива"),
    "RU-AMU": _("Восточный"),
    "RU-CHU": _("Чукотка"),
}

# Подпись на самой панораме и дополнительное имя для поиска. В ленте
# остаётся город или местность, а порядок маршрута задаёт PANORAMAS.
LANDMARKS = {
    "RU-ALT": _("Водяная мельница"),
    "RU-DA": _("Гуниб"),
    "RU-KAM": _("Скалы Три Брата"),
    "RU-KHM": _("Археопарк"),
    "RU-TOM": _("Дом с жар-птицами"),
    "RU-TY": _("Центр Азии"),
}


def panorama(code: str) -> str:
    """У иллюстрации один адрес для обеих тем."""
    if not code.startswith("RU-") or not code[3:].isalpha():
        return ""
    return static(f"img/atlas/{code.removeprefix('RU-').lower()}.svg")


def itinerary(
    state: dict[str, Any],
    preferred: str,
    choices: list[FeaturedSeries],
    *,
    route: str = "journey",
    place: str = "",
) -> dict[str, Any]:
    """Закреплённый регион открывается первым, иначе точка старта меняется раз в день."""
    places = {
        code: {
            "code": code,
            "name": name,
            "href": href,
            "caption": PANORAMAS.get(code, capital or name),
            "landmark": LANDMARKS.get(code, ""),
            "capital": capital,
            "image": panorama(code),
        }
        for code, name, href, capital in zip(
            state["codes"], state["names"], state["links"], state["capitals"], strict=True
        )
    }
    if not places:
        return {}
    illustrated = [code for code in PANORAMAS if code in places]
    illustrated.extend(code for code in places if code not in PANORAMAS)
    start = timezone.localdate().toordinal() % len(illustrated)
    order = illustrated[start:] + illustrated[:start]
    if preferred in places:
        order = [preferred, *[code for code in order if code != preferred]]
    routes: dict[str, Any] = {
        "journey": {"title": _("Путешествие"), "stops": order},
        "volga": {
            "title": _("По Волге"),
            "stops": [
                "RU-TVE",
                "RU-YAR",
                "RU-KOS",
                "RU-NIZ",
                "RU-CU",
                "RU-TA",
                "RU-ULY",
                "RU-SAM",
                "RU-SAR",
                "RU-VGG",
                "RU-AST",
            ],
        },
        "sea": {
            "title": _("Города у моря"),
            "stops": ["RU-KGD", "RU-SPE", "RU-MUR", "RU-PRI", "RU-KAM", "RU-KDA"],
        },
        "north": {
            "title": _("Северо-Запад"),
            "stops": [
                "RU-KR",
                "RU-MUR",
                "RU-ARK",
                "RU-NEN",
                "RU-KO",
                "RU-VLG",
                "RU-NGR",
                "RU-PSK",
                "RU-SPE",
                "RU-LEN",
                "RU-KGD",
            ],
        },
        "mountains": {
            "title": _("Горные тропы"),
            "stops": [
                "RU-AD",
                "RU-KC",
                "RU-KB",
                "RU-SE",
                "RU-IN",
                "RU-DA",
                "RU-CHE",
                "RU-AL",
                "RU-KEM",
                "RU-ZAB",
                "RU-KAM",
            ],
        },
        "east": {
            "title": _("С запада на восток"),
            "stops": [
                "RU-KGD",
                "RU-PSK",
                "RU-SPE",
                "RU-KR",
                "RU-YAR",
                "RU-NIZ",
                "RU-TA",
                "RU-KYA",
                "RU-SA",
                "RU-PRI",
                "RU-KAM",
            ],
        },
    }
    for path in routes.values():
        path["stops"] = [code for code in path["stops"] if code in places]
    for item in choices:
        years = ranked_years(item.key)
        if not years:
            continue
        routes[item.key] = {
            "year": years[-1],
            "direction": _("От меньшего к большему")
            if item.polarity == "negative"
            else _("От большего к меньшему"),
            "title": item.short_title,
            "url": reverse("core:home-route") + f"?series={item.key}",
        }
        if item.key == route:
            data = ranking(item)
            if data.get("stops"):
                stops = [code for code in data["stops"] if code in places]
                if stops:
                    routes[route].update({**data, "stops": stops})
    routes = {key: path for key, path in routes.items() if path.get("stops") or path.get("url")}
    return {
        "routes": routes,
        "scenes": [places[code] for code in order],
        "mine": preferred == order[0],
        "count": len(places),
        **_initial_view(places, routes, route, place),
    }


def _initial_view(
    places: dict[str, dict[str, Any]], routes: dict[str, Any], route: str, place: str
) -> dict[str, Any]:
    """Отдать по ссылке сразу нужную панораму и её соседей, включая режим без сценариев."""
    if not routes.get(route, {}).get("stops"):
        route = "journey"
    path = routes[route]
    stops = path["stops"]
    index = stops.index(place) if place in stops else 0
    size = 3
    start = min(index - index % size, max(0, len(stops) - size))
    values = path.get("values", {})
    visible = [
        {**places[code], "value": values.get(code, "")} for code in stops[start : start + size]
    ]
    return {
        "active": route,
        "title": path["title"],
        "first": visible[index - start],
        "visible": visible,
        "position": index + 1,
        "at_start": route == "journey" and index == 0,
        "total": len(stops),
        "year": path.get("year"),
    }


def ranking(item: FeaturedSeries) -> dict[str, Any]:
    """Маршрут от лучшего значения. Места при равенстве берём из витрины рангов."""
    periods = ranked_years(item.key)
    if not periods:
        return {}
    ascending = item.polarity == "negative"
    rows = ranking_table(item.key, periods[-1], ascending=ascending)
    labels = {
        row["territory_code"]: (
            f"№ {row['rank_asc' if ascending else 'rank_desc']} · "
            f"{ru_number(row['value'], item.precision)} {item.unit_label}"
        )
        for row in rows
        if row["value"] is not None
    }
    return {"stops": list(labels), "values": labels, "year": periods[-1]}


# Обложки тем. География ответа зависит от года и показателя.
COVERS = {
    "Y477110395:00": "basket",
    "Y477110380:00": "flats",
    "RL_MORTGAGE_COUNT_PC:00": "mortgage",
    "Y477110197:00": "move",
    "Y477110402:00": "birth",
    "Y477110441:00": "doctors",
    "Y477110410:00": "school",
    "RL_SME_COUNT_PC:00": "shop",
    "RL_RETAIL_DEBT_PC:00": "credit",
    "Y477110152:00": "internet",
    "Y477110496:00": "road",
    "Y477110053:00": "air",
}


# Смежные вопросы для жилья, зарплат, бедности, безработицы и продолжительности жизни.
RELATED = {
    "Y477110226:00": ("Y477110380:00", "RL_MORTGAGE_COUNT_PC:00", "Y477110197:00"),
    "Y477110378:00": ("Y477110395:00", "RL_RETAIL_DEBT_PC:00", "RL_SME_COUNT_PC:00"),
    "Y477110463:00": ("RL_RETAIL_DEBT_PC:00", "Y477110395:00", "RL_MORTGAGE_COUNT_PC:00"),
    "Y477110418:00": ("RL_SME_COUNT_PC:00", "Y477110197:00", "RL_RETAIL_DEBT_PC:00"),
    "Y477110256:00": ("Y477110402:00", "Y477110053:00", "Y477110496:00"),
}


def stories(cards: list[dict[str, Any]], metric: str = "") -> list[dict[str, Any]]:
    """Сохранять порядок тем, отдавая приоритет выбранным регионам и смежным вопросам."""
    if not cards:
        return []
    for card in cards:
        topic = COVERS.get(card["series"].key)
        card["image"] = static(f"img/atlas/topics/{topic}.svg") if topic else ""
    related = RELATED.get(metric, ())
    return sorted(cards, key=lambda card: (not card["selected"], card["series"].key not in related))
