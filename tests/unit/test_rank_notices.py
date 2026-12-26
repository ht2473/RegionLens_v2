"""Сопоставимость годовых мест и выбор периода."""

from apps.core.charts import bump_option
from apps.rankings.comparability import RankContext, _mixed_years
from apps.rankings.panel import _spark


def test_census_window() -> None:
    old = "Данные за 2011‒2021 годы публикуются без учета итогов ВПН-2020"
    new = "Данные за 2011–2021 годы пересчитаны с учётом итогов ВПН-2020"
    mixed = _mixed_years(
        [
            {"year": year, "territory_code": code, "note": note}
            for year in [2020, 2021, 2022]
            for code, note in [("A", old), ("B", new)]
        ]
    )
    assert mixed == {2020, 2021}
    context = RankContext({}, [(2022, "перепись", "", False)], mixed)
    assert not context.notice([2023, 2022]).text
    history = context.notice([2020, 2021, 2022, 2023])
    assert "2020–2021" in history.text
    assert history.marks == (2022,)
    assert not history.cuts
    assert "2020–2021" not in context.notice([2023, 2021]).text


def test_membership_and_scope() -> None:
    context = RankContext(
        {2019: {"A"}, 2020: {"B"}, 2021: {"A"}}, [(2020, "округ", "FO", False)], set()
    )
    assert not context.notice([2021, 2019]).text
    history = context.notice([2019, 2020, 2021])
    assert history.marks == (2020, 2021)
    assert "округ" not in history.text


def test_rank_breaks_and_missing_year() -> None:
    context = RankContext({}, [(2021, "методика", "", True)], set())
    years = [2018, 2020, 2021, 2022]
    notice = context.notice(years)
    spark = _spark(years, dict.fromkeys(years, 1), notice)
    assert spark and spark["path"].count("M") == 3
    assert len(spark["isolated"]) == 2
    option = bump_option(
        years,
        [{"values": [2, 1, 1, 3], "name": "A", "primary": True}],
        max_rank=3,
        marks=notice.marks,
        cuts=notice.cuts,
    )
    first, last = option["series"]
    assert first["markLine"]["data"][0]["xAxis"] == "2021"
    assert not first["markLine"]["data"][0]["label"]["show"]
    assert first["data"] == [2, 1, None, None]
    assert last["data"] == [None, None, 1, 3]
    assert "endLabel" not in first
