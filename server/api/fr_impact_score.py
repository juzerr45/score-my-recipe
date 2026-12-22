"""French environmental impact score business logic.

The score is computed by Open Food Facts (through ecobalyse). We send OFF the
recipe as structured ingredients (taxonomy ids, weights, labels, origins)
through the ``product_services`` endpoint, then map its response into our own
typed response.

Ingredient ids are language-neutral, so the OFF call does not depend on the
request language. The language is only used to localize the ingredient names
we echo back in our response.
"""

import logging

import api.exceptions as exceptions
import api.off as off
import api.types as types

logger = logging.getLogger(__name__)

# The only country supported by the FR impact score for now. Kept as a constant
# because it is a business rule (expected to grow in the future).
SUPPORTED_COUNTRY = "FR"


async def ingredient_name(lang: str, ingredient: types.RecipeIngredientInput) -> str:
    """Display name of an ingredient: taxonomy label by id, else the free-text name.

    The label is resolved from the OFF ingredients taxonomy in the request
    language, so it does not depend on the wording the frontend sent.
    """
    codified = ingredient.codified_ingredient
    if codified is not None:
        name = await off.localized_ingredient_label(lang, codified.id)
        if name is not None:
            return name
    return ingredient.name


def total_mass_g(ingredients: list[types.RecipeIngredientInput]) -> float:
    """The total product mass in grams, sent to OFF as ``product_quantity``.

    OFF's ecobalyse computation needs a product quantity to turn the per-100
    values into a per-product score; without it the computation is skipped
    (``unknown_product_quantity``). It is the sum of the ingredient weights,
    which are all expressed in grams.
    """
    return sum(ingredient.weight for ingredient in ingredients)


def ecobalyse_match(
    ingredient: types.OFFEnvironmentalImpactIngredient,
) -> types.FrImpactEcobalyse | None:
    """The ecobalyse match of an OFF ingredient, or ``None`` when not scored.

    A direct ``ecobalyse_id`` wins over a proxy; a proxy uses its
    ``ecobalyse_proxy_name``. When neither is present, the ingredient could not
    be scored.
    """
    if ingredient.ecobalyse_id:
        return types.FrImpactEcobalyse(
            id=ingredient.ecobalyse_id,
            name=ingredient.ecobalyse_name or "",
            is_proxy=False,
        )
    if ingredient.ecobalyse_proxy_id:
        return types.FrImpactEcobalyse(
            id=ingredient.ecobalyse_proxy_id,
            name=ingredient.ecobalyse_proxy_name or "",
            is_proxy=True,
        )
    return None


def _to_stages(stages: types.OFFEnvironmentalImpactStages | None) -> types.FrImpactStages:
    """Map OFF stages to our response model (all optional)."""
    if stages is None:
        return types.FrImpactStages()
    return types.FrImpactStages(
        assembly=stages.assembly,
        distribution=stages.distribution,
        end_of_life=stages.end_of_life,
        materials=stages.materials,
        packaging=stages.packaging,
        transform=stages.transform,
        transports=stages.transports,
        usage=stages.usage,
    )


def _to_composition(
    composition: list[types.OFFEnvironmentalImpactComposition],
) -> list[types.FrImpactCompositionItem]:
    """Map OFF composition entries, skipping the ones without a usable score."""
    items: list[types.FrImpactCompositionItem] = []
    for entry in composition:
        if entry.score is None or entry.score.ecs is None:
            continue
        items.append(
            types.FrImpactCompositionItem(
                name=entry.name or "",
                mass=entry.mass or 0.0,
                score=types.FrImpactCompositionScore(ecs=entry.score.ecs),
            )
        )
    return items


async def build_response(
    recipe: types.RecipeInput,
    off_ingredients: list[types.OFFEnvironmentalImpactIngredient],
    impact: types.OFFEnvironmentalImpact,
    lang: str,
) -> types.FrImpactScoreResponse:
    """Map a computed OFF environmental impact to our typed response.

    ``off_ingredients`` must be aligned with ``recipe`` (same length and order),
    which :func:`compute_fr_impact_score` guarantees before calling this.
    The response ingredients reuse the request line ids, so per-ingredient
    results can be correlated back to the input rows like the green-score.
    """
    ecobalyse_response = impact.ecobalyse_response
    # compute_fr_impact_score guarantees a computed response with scores.
    assert ecobalyse_response is not None and ecobalyse_response.score is not None
    assert ecobalyse_response.score.ecs is not None
    assert impact.ecs_per is not None
    assert impact.ecs_per_100g_or_100ml is not None

    ingredients: list[types.FrImpactIngredient] = []
    missing_ingredient_ids: list[str] = []
    for line, off_ingredient in zip(recipe, off_ingredients):
        match = ecobalyse_match(off_ingredient)
        if match is None:
            missing_ingredient_ids.append(line.id)
        ingredients.append(
            types.FrImpactIngredient(
                id=line.id,
                name=await ingredient_name(lang, line),
                taxonomy_id=(off_ingredient.id if off_ingredient.is_in_taxonomy else None),
                ecobalyse=match,
            )
        )

    return types.FrImpactScoreResponse(
        ecs_per_product=impact.ecs_per_product
        if impact.ecs_per_product is not None
        else ecobalyse_response.score.ecs,
        ecs_per_100g_or_100ml=impact.ecs_per_100g_or_100ml,
        ecs_per=impact.ecs_per,
        stages=_to_stages(ecobalyse_response.stages),
        composition=_to_composition(ecobalyse_response.composition),
        ingredients=ingredients,
        missing_ingredient_ids=missing_ingredient_ids,
    )


async def compute_fr_impact_score(
    request: types.FrImpactScoreRequest,
) -> types.FrImpactScoreResponse:
    """Compute the french environmental impact score of a recipe.

    Steps:
    1. check the country is supported (France only for now),
    2. call OFF ``product_services`` with the structured ingredients, which
       returns the score and the (matched) ingredients,
    3. ensure OFF returned as many ingredients as the request had (else the
       score would be about a different recipe),
    4. map OFF's response to our own response.

    When ``request.debug`` is set, the response ``debug`` field is filled with
    OFF's whole raw response.

    :raises exceptions.FrImpactUnsupportedCountryError: unsupported country
    :raises exceptions.FrImpactSkippedError: OFF skipped the computation
    :raises exceptions.FrImpactParseError: OFF returned a different number of ingredients
    :raises exceptions.FrImpactOFFError: the OFF call failed
    """
    if request.country != SUPPORTED_COUNTRY:
        raise exceptions.FrImpactUnsupportedCountryError(request.country)

    lang = request.lang or "en"
    mass_g = total_mass_g(request.ingredients)
    off_response, off_raw = await off.get_environmental_impact(
        request.ingredients, mass_g, request.packaging
    )

    impact = off_response.product.environmental_impact
    if impact is None:
        raise exceptions.FrImpactOFFError("environmental impact is missing from the OFF response")
    if impact.ecobalyse_skipped:
        raise exceptions.FrImpactSkippedError(impact.ecobalyse_skip_reason)
    if (
        impact.ecobalyse_response is None
        or impact.ecobalyse_response.score is None
        or impact.ecobalyse_response.score.ecs is None
        or impact.ecs_per is None
        or impact.ecs_per_100g_or_100ml is None
    ):
        raise exceptions.FrImpactOFFError("ecobalyse response is missing from the OFF response")

    off_ingredients = off_response.product.ingredients
    if len(off_ingredients) != len(request.ingredients):
        raise exceptions.FrImpactParseError(len(request.ingredients), len(off_ingredients))

    response = await build_response(request.ingredients, off_ingredients, impact, lang)
    if request.debug and off_raw is not None:
        response.debug = types.FrImpactScoreDebug(off_response=off_raw)
    return response
