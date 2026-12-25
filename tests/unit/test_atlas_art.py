"""Целостность панорам и вариантов знака RegionLens."""

import json
import re
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "static" / "img"
SVG = "{http://www.w3.org/2000/svg}"


def test_atlas_illustrations_are_static_and_self_contained() -> None:
    """Вставки и отражения ссылаются только на определения внутри своего SVG."""
    atlas = IMAGES / "atlas"
    assert len(list(atlas.glob("*.svg"))) == 85
    drawings = {}
    for file in atlas.rglob("*.svg"):
        source = file.read_text(encoding="utf-8")
        root = ElementTree.fromstring(source)
        assert root.get("viewBox") == "0 0 1200 560", file
        assert root.findtext(f"{SVG}title"), file
        assert "prefers-color-scheme" in source, file
        # Неопределённая краска в SVG может дать чёрный силуэт в обеих темах.
        used = set(re.findall(r"var\((--[\w-]+)\)", source))
        palette = set(re.findall(r"(--[\w-]+)\s*:", source))
        assert used and not used.difference(palette), file
        ids = [node.attrib["id"] for node in root.iter() if "id" in node.attrib]
        assert len(set(ids)) == len(ids), file
        assert {"night-mode", "day-mode"} <= set(ids), file
        refs = set(re.findall(r"url\(#([^)]+)\)", source))
        for node in root.iter():
            assert node.tag.removeprefix(SVG) not in {
                "image",
                "script",
                "animate",
                "animateTransform",
                "set",
            }, file
            for key, value in node.attrib.items():
                if key in {"r", "rx", "ry", "width", "height"}:
                    assert not value.startswith("-"), file
                if key.endswith("href"):
                    assert value.startswith("#"), file
                    refs.add(value[1:])
        assert not refs.difference(ids), file
        # Название, палитра и фон могут меняться при одинаковой композиции.
        geometry = tuple(node.attrib["d"] for node in root.iter() if "d" in node.attrib)
        assert geometry and geometry not in drawings, (file, drawings.get(geometry))
        drawings[geometry] = file


def test_all_panoramas_have_bilingual_sourced_details() -> None:
    """У каждой сцены есть локальная справка и точка в границах исходного SVG."""
    data = json.loads((ROOT / "apps/core/sights.json").read_text(encoding="utf-8"))
    atlas = IMAGES / "atlas"
    assert set(data) == {f"RU-{file.stem.upper()}" for file in atlas.glob("*.svg")}
    for record in data.values():
        assert record["url"].startswith("https://")
        x, y = record["anchor"]
        assert 0 < x < 1200 and 0 < y < 560
        for language in ("ru", "en"):
            name, fact = record[language]
            assert name and name not in fact and 100 <= len(fact) <= 260


def test_lens_mark_is_consistent() -> None:
    """Выравнивание столбцов и перекрытие их краёв ободом во всех размерах."""
    marks = [IMAGES / "logo.svg", IMAGES / "favicon.svg", ROOT / "templates/partials/_lens.html"]
    bars = []
    for mark in marks:
        root = ElementTree.parse(mark)
        group = root.find(f".//{SVG}g[@clip-path]")
        rim = root.find(f".//{SVG}circle[@class='rim']")
        clip = root.find(f".//{SVG}clipPath/{SVG}circle")
        assert group is not None and rim is not None and clip is not None
        assert group.find(f"{SVG}circle[@class='sun']") is not None
        assert list(root.iter()).index(group) < list(root.iter()).index(rim)
        for key in ("cx", "cy"):
            assert rim.get(key) == clip.get(key)
        inner = float(rim.attrib["r"]) - float(rim.attrib["stroke-width"]) / 2
        assert inner < float(clip.attrib["r"]) < float(rim.attrib["r"])
        bars.append([item.attrib["d"] for item in group.findall(f"{SVG}path")])
    assert len(bars[0]) == 3 and bars[0] == bars[1] == bars[2]
