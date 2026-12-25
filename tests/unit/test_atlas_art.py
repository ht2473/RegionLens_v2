"""Целостность панорам и вариантов знака RegionLens."""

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
