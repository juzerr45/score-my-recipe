"""Tests for the french environmental impact score business logic.

These tests exercise the OFF request building, the OFF response mapping and the
request-level rules (country, skip, ingredient count) without any network call:
the OFF call is replaced by an inline response built with the same models the
production code consumes.
"""

import pytest

import api.exceptions as exceptions
import api.fr_impact_score as fr_impact_score
import api.off as off
import api.types as types
from tests.helpers import (
    build_ingredient_obj,
    create_taxonomy,
    create_taxonomy_node,
    patch_ingredients_taxonomy,
)


def _ingredients_taxonomy():
    """A small ingredients taxonomy with english and french names."""
    return create_taxonomy(
        {
            "en:apple": create_taxonomy_node("en:apple", names={"en": "Apple", "fr": "Pomme"}),
            "en:egg": create_taxonomy_node("en:egg", names={"en": "Egg", "fr": "Œuf"}),
        }
    )


# --- product_services request building ----------------------------------------


def test_product_service_ingredient_matched_with_labels_and_origin():
    """A matched ingredient sends its taxonomy id, weight, labels and origin."""
    ingredient = build_ingredient_obj(
        "i1",
        "my apple",
        taxonomy_id="en:apple",
        weight=150.0,
        origin="en:france",
        labels=["en:organic", "en:vegan"],
    )
    entry = off.product_service_ingredient(ingredient)
    assert entry == {
        "id": "en:apple",
        "quantity_g": 150.0,
        "labels": "en:organic,en:vegan",
        "origins": "en:france",
    }


def test_product_service_ingredient_unmatched_uses_free_text_name():
    """An unmatched ingredient sends its free-text name (no labels/origin)."""
    ingredient = build_ingredient_obj("i1", "mystery", taxonomy_id=None, weight=42.0)
    assert off.product_service_ingredient(ingredient) == {"id": "mystery", "quantity_g": 42.0}


def test_product_service_ingredient_drops_free_text_labels_and_origin():
    """Free-text (non-taxonomized) labels and origins are dropped."""
    ingredient = build_ingredient_obj("i1", "apple", taxonomy_id="en:apple", weight=100.0)
    ingredient.labels = [types.TaxonomyItem(id=None, label="maison", is_in_taxonomy=False)]
    ingredient.origin = types.TaxonomyItem(id=None, label="Bretagne", is_in_taxonomy=False)
    assert off.product_service_ingredient(ingredient) == {"id": "en:apple", "quantity_g": 100.0}


def test_build_environmental_impact_body():
    """The body includes ingredients and optional recipe packaging."""
    recipe = [
        build_ingredient_obj("i1", "apple", taxonomy_id="en:apple", weight=100.0),
        build_ingredient_obj("i2", "egg", taxonomy_id="en:egg", weight=50.0),
    ]
    packaging = [
        types.RecipePackagingInput(
            number_of_units=1,
            shape="en:bottle",
            material="en:plastic",
            recycling="en:recycle",
            weight_measured=10.0,
        )
    ]

    body = off.build_environmental_impact_body(recipe, 150.0, packaging)

    assert body["lc"] == "en"
    assert body["services"] == [
        "extend_ingredients",
        "estimate_ingredients_percent",
        "estimate_environmental_impact",
    ]
    assert body["fields"] == ["ingredients", "environmental_impact", "misc_tags"]

    product = body["product"]
    assert product["lc"] == "en"
    assert product["product_quantity"] == 150.0
    assert product["product_quantity_unit"] == "g"
    assert [ing["id"] for ing in product["ingredients"]] == ["en:apple", "en:egg"]
    assert product["packagings"] == [
        {
            "number_of_units": 1,
            "shape": "en:bottle",
            "material": "en:plastic",
            "recycling": "en:recycle",
            "weight_measured": 10.0,
        }
    ]


def test_total_mass_sums_weights():
    """The total mass is the sum of the ingredient grams (numeric, for OFF)."""
    recipe = [
        build_ingredient_obj("i1", "apple", taxonomy_id="en:apple", weight=100.0),
        build_ingredient_obj("i2", "egg", taxonomy_id="en:egg", weight=50.5),
    ]
    assert fr_impact_score.total_mass_g(recipe) == 150.5


@pytest.mark.asyncio
async def test_get_environmental_impact_decodes_the_response_json(monkeypatch):
    """The SDK returns a raw ``Response``; we decode its JSON body."""
    payload = {
        "product": {
            "environmental_impact": {
                "ecs_per": "100g",
                "ecs_per_100g_or_100ml": 1.0,
                "ecs_per_product": 2.0,
                "ecobalyse_response": {"score": {"ecs": 2.0}},
            },
            "ingredients": [{"id": "en:egg", "is_in_taxonomy": 1}],
            "misc_tags": [],
        }
    }
    seen = {}

    class FakeResponse:
        def json(self):
            return payload

    def fake_send(url, body, api_config):
        seen["url"] = url
        seen["body"] = body
        return FakeResponse()

    monkeypatch.setattr(off.off_api_module, "send_json_post_request", fake_send)
    recipe = [build_ingredient_obj("i1", "egg", taxonomy_id="en:egg", weight=100.0)]
    result, raw = await off.get_environmental_impact(recipe, 100.0)
    assert seen["url"].endswith("/api/v3/product_services")
    assert seen["body"]["product"]["product_quantity"] == 100.0
    assert raw == payload
    impact = result.product.environmental_impact
    assert impact is not None
    assert impact.ecs_per_product == 2.0


@pytest.mark.asyncio
async def test_get_environmental_impact_wraps_http_errors(monkeypatch):
    """An HTTP error from the SDK becomes a ``FrImpactOFFError``."""

    def fake_send(url, body, api_config):
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(off.off_api_module, "send_json_post_request", fake_send)
    recipe = [build_ingredient_obj("i1", "egg", taxonomy_id="en:egg", weight=100.0)]
    with pytest.raises(exceptions.FrImpactOFFError):
        await off.get_environmental_impact(recipe, 100.0)


# --- ingredient name ----------------------------------------------------------


@pytest.mark.asyncio
async def test_ingredient_name_uses_localized_taxonomy_label():
    """A matched ingredient name is the taxonomy label in the request language."""
    ingredient = build_ingredient_obj("i1", "my apple", taxonomy_id="en:apple")
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        assert await fr_impact_score.ingredient_name("fr", ingredient) == "Pomme"


@pytest.mark.asyncio
async def test_ingredient_name_falls_back_to_free_text_name():
    """Without a match (or an unknown id), the free-text name is used."""
    unmatched = build_ingredient_obj("i1", "mystery", taxonomy_id=None)
    unknown = build_ingredient_obj("i2", "weird", taxonomy_id="en:not-known")
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        assert await fr_impact_score.ingredient_name("en", unmatched) == "mystery"
        assert await fr_impact_score.ingredient_name("en", unknown) == "weird"


# --- ecobalyse match ----------------------------------------------------------


def _off_ingredient(**kwargs) -> types.OFFEnvironmentalImpactIngredient:
    return types.OFFEnvironmentalImpactIngredient(id="en:egg", **kwargs)


def test_ecobalyse_match_direct():
    """A direct ecobalyse id wins and is not a proxy."""
    match = fr_impact_score.ecobalyse_match(
        _off_ingredient(ecobalyse_id="direct-id", ecobalyse_name="Direct")
    )
    assert match == types.FrImpactEcobalyse(id="direct-id", name="Direct", is_proxy=False)


def test_ecobalyse_match_proxy():
    """A proxy match uses the proxy id and name, flagged as proxy."""
    match = fr_impact_score.ecobalyse_match(
        _off_ingredient(ecobalyse_proxy_id="proxy-id", ecobalyse_proxy_name="Proxy")
    )
    assert match == types.FrImpactEcobalyse(id="proxy-id", name="Proxy", is_proxy=True)


def test_ecobalyse_match_direct_wins_over_proxy():
    """When both ids exist, the direct id wins."""
    match = fr_impact_score.ecobalyse_match(
        _off_ingredient(
            ecobalyse_id="direct-id",
            ecobalyse_name="Direct",
            ecobalyse_proxy_id="proxy-id",
            ecobalyse_proxy_name="Proxy",
        )
    )
    assert match is not None
    assert match.is_proxy is False
    assert match.id == "direct-id"


def test_ecobalyse_match_none():
    """Neither id means the ingredient is not scored."""
    assert fr_impact_score.ecobalyse_match(_off_ingredient()) is None


# --- response mapping ---------------------------------------------------------


def _impact(*, skipped=None, reason=None, composition=None):
    """Build an OFF environmental impact with a small composition and stages."""
    return types.OFFEnvironmentalImpact(
        ecs_per="100g",
        ecs_per_100g_or_100ml=102.67,
        ecs_per_product=2464.03,
        ecobalyse_skipped=skipped,
        ecobalyse_skip_reason=reason,
        ecobalyse_response=types.OFFEnvironmentalImpactEcobalyseResponse(
            composition=composition
            if composition is not None
            else [
                types.OFFEnvironmentalImpactComposition(
                    name="egg",
                    mass=1.2,
                    score=types.OFFEnvironmentalImpactCompositionScore(ecs=2062.9),
                ),
                # an entry without a score is skipped
                types.OFFEnvironmentalImpactComposition(name="water", mass=0.1),
            ],
            score=types.OFFEnvironmentalImpactCompositionScore(ecs=2464.03),
            stages=types.OFFEnvironmentalImpactStages(
                materials=2122.8, transports=337.419, end_of_life=0
            ),
        ),
    )


@pytest.mark.asyncio
async def test_build_response_maps_scores_stages_composition_and_ingredients():
    """The response maps scores, stages, composition and aligns ingredients by index."""
    recipe = [
        build_ingredient_obj("i1", "egg", taxonomy_id="en:egg", weight=120.0),
        build_ingredient_obj("i2", "mystery", taxonomy_id=None, weight=10.0),
    ]
    off_ingredients = [
        types.OFFEnvironmentalImpactIngredient(
            id="en:egg",
            is_in_taxonomy=1,
            ecobalyse_id="direct-id",
            ecobalyse_name="Direct",
        ),
        # not in taxonomy, no ecobalyse match
        types.OFFEnvironmentalImpactIngredient(id="en:unknown", is_in_taxonomy=0),
    ]
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        response = await fr_impact_score.build_response(recipe, off_ingredients, _impact(), "en")

    assert response.ecs_per_product == 2464.03
    assert response.ecs_per_100g_or_100ml == 102.67
    assert response.ecs_per == "100g"
    # stages are mapped and camelCased at the wire level
    assert response.stages.materials == 2122.8
    assert response.stages.end_of_life == 0
    # composition keeps only entries with a score
    assert [item.name for item in response.composition] == ["egg"]
    assert response.composition[0].score.ecs == 2062.9
    # ingredients reuse the request line ids and the localized taxonomy label
    assert [ing.id for ing in response.ingredients] == ["i1", "i2"]
    assert response.ingredients[0].name == "Egg"
    assert response.ingredients[1].name == "mystery"
    assert response.ingredients[0].taxonomy_id == "en:egg"
    assert response.ingredients[1].taxonomy_id is None
    assert response.ingredients[1].ecobalyse is None
    # only the unmatched ingredient is missing
    assert response.missing_ingredient_ids == ["i2"]


@pytest.mark.asyncio
async def test_build_response_camel_cases_the_wire_keys():
    """The serialized response uses camelCase keys (frontend contract)."""
    recipe = [build_ingredient_obj("i1", "egg", taxonomy_id="en:egg", weight=120.0)]
    off_ingredients = [
        types.OFFEnvironmentalImpactIngredient(
            id="en:egg", is_in_taxonomy=1, ecobalyse_id="direct-id", ecobalyse_name="D"
        )
    ]
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        response = await fr_impact_score.build_response(recipe, off_ingredients, _impact(), "en")
    data = response.model_dump(by_alias=True)
    assert data["ecsPerProduct"] == 2464.03
    assert data["ecsPer100gOr100ml"] == 102.67
    assert data["stages"]["endOfLife"] == 0
    assert data["ingredients"][0]["taxonomyId"] == "en:egg"
    assert data["ingredients"][0]["ecobalyse"]["isProxy"] is False
    assert data["missingIngredientIds"] == []


# --- compute_fr_impact_score --------------------------------------------------


def _request(country="FR", lang="en", ingredients=None, debug=False) -> types.FrImpactScoreRequest:
    return types.FrImpactScoreRequest(
        country=country,
        lang=lang,
        debug=debug,
        ingredients=ingredients
        or [build_ingredient_obj("i1", "egg", taxonomy_id="en:egg", weight=120.0)],
    )


def _off_response(impact, ingredients) -> types.OFFEnvironmentalImpactResponse:
    return types.OFFEnvironmentalImpactResponse(
        product=types.OFFEnvironmentalImpactProduct(
            environmental_impact=impact, ingredients=ingredients
        )
    )


@pytest.mark.asyncio
async def test_compute_rejects_unsupported_country():
    """Only France is supported; another country is a client error."""
    with pytest.raises(exceptions.FrImpactUnsupportedCountryError):
        await fr_impact_score.compute_fr_impact_score(_request(country="ES"))


@pytest.mark.asyncio
async def test_compute_rejects_missing_country():
    """A missing country is rejected too."""
    with pytest.raises(exceptions.FrImpactUnsupportedCountryError):
        await fr_impact_score.compute_fr_impact_score(_request(country=None))


@pytest.mark.asyncio
async def test_compute_raises_on_skipped(monkeypatch):
    """A skipped computation raises with OFF's reason."""
    off_ingredients = [types.OFFEnvironmentalImpactIngredient(id="en:egg", is_in_taxonomy=1)]
    impact = types.OFFEnvironmentalImpact(ecobalyse_skipped=1, ecobalyse_skip_reason="too_little")

    async def fake_call(ingredients, total_mass_g, packaging=None):
        return _off_response(impact, off_ingredients), {}

    monkeypatch.setattr(fr_impact_score.off, "get_environmental_impact", fake_call)
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        with pytest.raises(exceptions.FrImpactSkippedError) as exc:
            await fr_impact_score.compute_fr_impact_score(_request())
    assert exc.value.reason == "too_little"
    assert "could not compute: too_little" in str(exc.value)


@pytest.mark.asyncio
async def test_compute_raises_parse_error_on_count_mismatch(monkeypatch):
    """A different number of returned ingredients is a parsing issue."""
    off_ingredients = [
        types.OFFEnvironmentalImpactIngredient(id="en:egg", is_in_taxonomy=1),
        types.OFFEnvironmentalImpactIngredient(id="en:apple", is_in_taxonomy=1),
    ]

    async def fake_call(ingredients, total_mass_g, packaging=None):
        return _off_response(_impact(), off_ingredients), {}

    monkeypatch.setattr(fr_impact_score.off, "get_environmental_impact", fake_call)
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        with pytest.raises(exceptions.FrImpactParseError) as exc:
            await fr_impact_score.compute_fr_impact_score(_request())
    assert exc.value.expected == 1
    assert exc.value.actual == 2


@pytest.mark.asyncio
async def test_compute_raises_off_error_when_response_is_missing(monkeypatch):
    """A response without ecobalyse_response is an upstream failure."""
    off_ingredients = [types.OFFEnvironmentalImpactIngredient(id="en:egg", is_in_taxonomy=1)]
    impact = types.OFFEnvironmentalImpact(ecs_per="100g")

    async def fake_call(ingredients, total_mass_g, packaging=None):
        return _off_response(impact, off_ingredients), {}

    monkeypatch.setattr(fr_impact_score.off, "get_environmental_impact", fake_call)
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        with pytest.raises(exceptions.FrImpactOFFError):
            await fr_impact_score.compute_fr_impact_score(_request())


@pytest.mark.asyncio
async def test_compute_passes_request_and_total_mass(monkeypatch):
    """The request ingredients and their summed mass are handed to OFF, mapped back."""
    seen = {}

    async def fake_call(ingredients, total_mass_g, packaging=None):
        seen["ingredients"] = ingredients
        seen["mass"] = total_mass_g
        off_ingredients = [
            types.OFFEnvironmentalImpactIngredient(
                id="en:egg",
                is_in_taxonomy=1,
                ecobalyse_id="direct-id",
                ecobalyse_name="Direct",
            )
        ]
        return _off_response(_impact(), off_ingredients), {}

    monkeypatch.setattr(fr_impact_score.off, "get_environmental_impact", fake_call)
    request = _request()
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        response = await fr_impact_score.compute_fr_impact_score(request)
    assert seen["ingredients"] == request.ingredients
    assert seen["mass"] == 120.0
    assert response.ecs_per_product == 2464.03
    assert response.ingredients[0].id == "i1"
    # No debug asked: debug stays empty and the raw-OFF call is not used.
    assert response.debug is None


@pytest.mark.asyncio
async def test_compute_debug_fills_raw_response(monkeypatch):
    """With ``debug``, the response carries OFF's raw JSON."""
    off_ingredients = [
        types.OFFEnvironmentalImpactIngredient(
            id="en:egg",
            is_in_taxonomy=1,
            ecobalyse_id="direct-id",
            ecobalyse_name="Direct",
        )
    ]
    off_response = _off_response(_impact(), off_ingredients)
    raw = {"product": {"environmental_impact": {}}}
    seen = {}

    async def fake_call(ingredients, total_mass_g, packaging=None):
        seen["mass"] = total_mass_g
        return off_response, raw

    monkeypatch.setattr(fr_impact_score.off, "get_environmental_impact", fake_call)
    with patch_ingredients_taxonomy(_ingredients_taxonomy()):
        response = await fr_impact_score.compute_fr_impact_score(_request(debug=True))
    assert response.debug is not None
    assert seen["mass"] == 120.0
    assert response.debug.off_response == raw
