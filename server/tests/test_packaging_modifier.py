"""Tests for the Green Score packaging modifier."""

import pytest

from api import off, score, types
from tests.helpers import create_taxonomy, create_taxonomy_node


@pytest.mark.asyncio
async def test_empty_packaging_returns_maximum_penalty():
    result = await score.compute_packaging_modifier([])
    assert result == -15.0


@pytest.mark.asyncio
async def test_packaging_modifier_uses_material_score_and_shape_ratio(monkeypatch):
    materials = create_taxonomy({
        "en:paper": create_taxonomy_node("en:paper"),
    })
    shapes = create_taxonomy({
        "en:box": create_taxonomy_node("en:box"),
    })

    async def get_materials():
        return materials

    async def get_shapes():
        return shapes

    monkeypatch.setattr(off, "get_packaging_materials_taxonomy", get_materials)
    monkeypatch.setattr(off, "get_packaging_shapes_taxonomy", get_shapes)

    properties = {
        ("en:paper", "environmental_score_score:en"): 80,
        ("en:box", "environmental_score_ratio:en"): 0.5,
    }

    monkeypatch.setattr(
        off,
        "_property_value",
        lambda node, prop: properties.get((node.id, prop)),
    )

    result = await score.compute_packaging_modifier([
        types.RecipePackagingInput(
            material="en:paper",
            shape="en:box",
        )
    ])

    # (100 - 80) * 0.5 = 10
    # 100 - 10 = 90; 90 / 10 - 10 = -1
    assert result == -1.0


@pytest.mark.asyncio
async def test_shape_specific_material_score_overrides_general_score(monkeypatch):
    materials = create_taxonomy({
        "en:paper": create_taxonomy_node("en:paper"),
        "en:paper.en:box": create_taxonomy_node("en:paper.en:box"),
    })
    shapes = create_taxonomy({
        "en:box": create_taxonomy_node("en:box"),
    })

    async def get_materials():
        return materials

    async def get_shapes():
        return shapes

    monkeypatch.setattr(off, "get_packaging_materials_taxonomy", get_materials)
    monkeypatch.setattr(off, "get_packaging_shapes_taxonomy", get_shapes)

    properties = {
        ("en:paper", "environmental_score_score:en"): 80,
        ("en:box", "environmental_score_ratio:en"): 1,
        ("en:paper.en:box", "environmental_score_score:en"): 50,
    }

    monkeypatch.setattr(
        off,
        "_property_value",
        lambda node, prop: properties.get((node.id, prop)),
    )

    result = await score.compute_packaging_modifier([
        types.RecipePackagingInput(
            material="en:paper",
            shape="en:box",
        )
    ])

    # The specific score of 50 overrides the general score of 80.
    assert result == -5.0
