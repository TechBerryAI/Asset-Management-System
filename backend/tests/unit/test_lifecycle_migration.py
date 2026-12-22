"""Revision graph and useful-life check comparison, without a database."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND / "alembic" / "versions"
REVISION_RE = re.compile(r"^revision:\s*str\s*=\s*['\"]([^'\"]+)['\"]", re.M)
DOWN_RE = re.compile(
    r"^down_revision:\s*Union\[str,\s*None\]\s*=\s*(None|['\"][^'\"]+['\"])",
    re.M,
)


def _load_revision():
    path = VERSIONS / "e8c1a4f2b7d9_add_asset_lifecycle_dates.py"
    spec = importlib.util.spec_from_file_location("lifecycle_revision", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _graph() -> dict[str, str | None]:
    graph: dict[str, str | None] = {}
    for path in sorted(VERSIONS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        revision = REVISION_RE.search(text)
        parent = DOWN_RE.search(text)
        assert revision is not None, path.name
        assert parent is not None, path.name
        raw_parent = parent.group(1)
        graph[revision.group(1)] = None if raw_parent == "None" else raw_parent.strip("'\"")
    return graph


@pytest.mark.unit
def test_migration_chain_has_one_head():
    graph = _graph()
    parents = {parent for parent in graph.values() if parent is not None}
    heads = sorted(revision for revision in graph if revision not in parents)
    roots = sorted(revision for revision, parent in graph.items() if parent is None)

    assert roots == ["d46e993fafa9"]
    assert heads == ["a8c2e4f6b1d3"]
    assert graph["e8c1a4f2b7d9"] == "d3e9a5b2c7f4"
    assert graph["a7f3c9e1d2b5"] == "e8c1a4f2b7d9"
    assert graph["c4e8b1a2d7f6"] == "a7f3c9e1d2b5"
    assert graph["d5a9c3e7b1f2"] == "c4e8b1a2d7f6"
    assert graph["f2a8c6b1e4d7"] == "d5a9c3e7b1f2"
    assert graph["b5d2e8f1a3c6"] == "f2a8c6b1e4d7"
    assert graph["c7e4a9b2f1d8"] == "b5d2e8f1a3c6"
    assert graph["d1a7e3c5b9f2"] == "c7e4a9b2f1d8"
    assert graph["e2b8f4d6a1c3"] == "d1a7e3c5b9f2"
    assert graph["f3c9a5e7b2d4"] == "e2b8f4d6a1c3"
    assert graph["a5d1c7e9f3b6"] == "f3c9a5e7b2d4"
    assert graph["b6e2d8f4a7c1"] == "a5d1c7e9f3b6"
    assert graph["c8f4a2e6b9d3"] == "b6e2d8f4a7c1"
    assert graph["e1b5c9d3f7a2"] == "c8f4a2e6b9d3"
    assert graph["d4f6a8c0e2b5"] == "c3e5a7b9d1f4"
    assert graph["e6b8c0d2f4a7"] == "d4f6a8c0e2b5"
    assert graph["f7a3c1e9b5d2"] == "e6b8c0d2f4a7"
    assert graph["a9d4b7e1c3f5"] == "f7a3c1e9b5d2"
    assert graph["a1b2c3d4e5f6"] == "a9d4b7e1c3f5"
    assert graph["e3c7a1b9d4f2"] == "a1b2c3d4e5f6"
    assert graph["f1a8c3e7b2d4"] == "e3c7a1b9d4f2"
    assert graph["a8c2e4f6b1d3"] == "f1a8c3e7b2d4"
    assert parents <= set(graph)


@pytest.mark.unit
def test_postgres_check_text_matches_the_required_predicate():
    normalize = _load_revision().normalize_check_definition
    stored = "CHECK (((useful_life_years IS NULL) OR (useful_life_years > (0)::numeric)))"
    written = "CHECK (useful_life_years IS NULL OR useful_life_years > 0)"

    assert normalize(stored) == "useful_life_years is null or useful_life_years > 0"
    assert normalize(written) == normalize(stored)
    assert normalize("CHECK (useful_life_years IS NULL OR useful_life_years >= 0)") != normalize(stored)
    assert normalize("CHECK (useful_life_years > 0)") != normalize(stored)
