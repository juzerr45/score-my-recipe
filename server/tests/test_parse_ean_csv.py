from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api import recipes


EAN = "3450970001137"

PRODUCT = {
    "product_quantity": "100",
    "product_quantity_unit": "g",
    "ingredients": [
        {
            "id": "en:apple",
            "text": "apple",
            "percent_estimate": 50,
        }
    ],
}


def mock_converted_ingredient():
    return SimpleNamespace(
        name="apple",
        codified_ingredient=None,
        labels=[],
        is_fresh_plant=False,
        is_in_season=False,
        origins=None,
    )


@pytest.mark.asyncio
async def test_ean_csv_product_count():
    with (
        patch(
            "api.recipes.off.get_product_by_barcode",
            new_callable=AsyncMock,
            return_value=PRODUCT,
        ),
        patch(
            "api.recipes.off_ingredient_to_recipe_ingredient",
            new_callable=AsyncMock,
            return_value=mock_converted_ingredient(),
        ),
    ):
        result = await recipes.parse_ean_csv(f"{EAN};2", "en")

    assert len(result.ingredients) == 1
    assert result.ingredients[0].weight == 100


@pytest.mark.asyncio
async def test_ean_csv_explicit_grams():
    with (
        patch(
            "api.recipes.off.get_product_by_barcode",
            new_callable=AsyncMock,
            return_value=PRODUCT,
        ),
        patch(
            "api.recipes.off_ingredient_to_recipe_ingredient",
            new_callable=AsyncMock,
            return_value=mock_converted_ingredient(),
        ),
    ):
        result = await recipes.parse_ean_csv(f"{EAN};;40", "en")

    assert result.ingredients[0].weight == 20


@pytest.mark.asyncio
async def test_ean_csv_reuses_product_lookup():
    with (
        patch(
            "api.recipes.off.get_product_by_barcode",
            new_callable=AsyncMock,
            return_value=PRODUCT,
        ) as mock_lookup,
        patch(
            "api.recipes.off_ingredient_to_recipe_ingredient",
            new_callable=AsyncMock,
            return_value=mock_converted_ingredient(),
        ),
    ):
        result = await recipes.parse_ean_csv(f"{EAN};1\n{EAN};2", "en")

    assert len(result.ingredients) == 2
    mock_lookup.assert_awaited_once_with(EAN)


@pytest.mark.asyncio
async def test_ean_csv_rejects_invalid_ean():
    with pytest.raises(Exception):
        await recipes.parse_ean_csv("invalid;2", "en")
