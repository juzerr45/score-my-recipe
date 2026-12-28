"""This is the programmatic API for recipes scoring.

Contains the recipe-level business logic: ingredient parsing and the
origins/labels/countries/ingredients taxonomies.
"""

import datetime
import logging
import re
import csv
import uuid
from typing import Optional

import openfoodfacts.taxonomy as taxonomy
from async_lru import alru_cache as async_lru_cache

import api.agribalyse as agribalyse
import api.csv_parse as csv_parse
import api.exceptions as exceptions
import api.off as off
import api.score_data as score_data
import api.types as types
import api.units as units
from api.lang import two_letter_lang_code

logger = logging.getLogger(__name__)


# A numeric value (with an eventual dot) and a eventual unit
QUANTITY_UNIT_REGEX = re.compile(r"^\s*(?P<value>\d+(\.\d+)?)\s*(?P<unit>.+)?\s*$")


async def _codified_ingredient(
    off_ingredient: types.OFFIngredient,
    lang: str,
    taxonomy_node: Optional[taxonomy.TaxonomyNode],
) -> Optional[types.CodifiedIngredient]:
    """Build the "environment match" of an OFF ingredient, or ``None``.

    The match is the taxonomy node OFF resolved the ingredient to,
    labelled in the requested language.
    It is independent from the user's wording (``RecipeIngredient.name``),
    which never depends on a match.
    """
    if taxonomy_node is None:
        return None
    label = off.taxonomy_lang_label_and_synonyms(lang, [taxonomy_node])[0][1]
    return types.CodifiedIngredient(id=taxonomy_node.id, label=label, is_in_taxonomy=True)


async def off_ingredient_to_recipe_ingredient(
    off_ingredient: types.OFFIngredient,
    lang: str,
) -> types.RecipeIngredient:
    """Convert an OFFIngredient to a RecipeIngredient.

    Notes are added with their message id and ICU params only;
    they are translated when the API returns the ingredient.
    """
    notes = []
    # handle labels: split by comma if present
    labels_obj = []
    if off_ingredient.labels:
        labels_ids = [label.strip() for label in off_ingredient.labels.split(",")]
        labels_taxonomy = await off.get_labels_taxonomy()
        labels_entries = [
            labels_taxonomy[label_id] for label_id in labels_ids if label_id in labels_taxonomy
        ]
        labels_data = off.taxonomy_lang_label_and_synonyms(lang, labels_entries)
        labels_obj = [
            types.TaxonomyItem(id=label_id, label=label_label, is_in_taxonomy=True)
            for label_id, label_label, _, _ in labels_data
        ]
    # handle origins: drop if multiple (contains comma)
    origins_str = off_ingredient.origins
    if origins_str and "," in origins_str:
        notes.append(types.Note(id="notes.dropped_origins", params={"origins": origins_str}))
        origins_str = None
    if origins_str:
        origins_taxonomy = await off.get_origins_taxonomy()
        origins_entry = origins_taxonomy[origins_str] if origins_str in origins_taxonomy else None
        origins_data = off.taxonomy_lang_label_and_synonyms(
            lang, [origins_entry] if origins_entry else []
        )
        origins_obj = [
            types.TaxonomyItem(id=origin_id, label=origin_label, is_in_taxonomy=True)
            for origin_id, origin_label, _, _ in origins_data
        ]
    else:
        origins_obj = None
    # handle original quantity and unit
    quantity_value = None
    raw_unit = None
    if off_ingredient.quantity is not None:
        # get quantity / unit
        matched = QUANTITY_UNIT_REGEX.match(off_ingredient.quantity)
        if matched:
            if matched.group("value"):
                quantity_value = float(matched.group("value"))
            if matched.group("unit"):
                raw_unit = matched.group("unit")
    # Resolve the raw unit string into a structured TaxonomyItem
    # (a taxonomy unit, a free-text entry, or the 'item' sentinel).
    # The ingredient id lets the 'item' sentinel be labelled with the
    # ingredient's name (e.g. "3 eggs" rather than "3 item").
    quantity_unit = await units.resolve_unit_to_taxonomy_item(raw_unit, lang, off_ingredient.id)

    # resolve the taxonomy node (the "environment match") and its seasonality
    is_fresh_plant, is_in_season = None, None
    taxonomy_node = None
    if off_ingredient.id:
        ingredients_taxonomy = await off.get_ingredients_taxonomy()
        if off_ingredient.id in ingredients_taxonomy:
            taxonomy_node = ingredients_taxonomy[off_ingredient.id]
            is_fresh_plant, is_in_season = get_seasonality_info(taxonomy_node)
    codified_ingredient = await _codified_ingredient(off_ingredient, lang, taxonomy_node)
    ingredient = types.RecipeIngredient(
        # we use the name OFF returned, it normally matches the user's text
        # without labels, origins and quantity
        name=off_ingredient.text,
        codified_ingredient=codified_ingredient,
        quantity_g=off_ingredient.quantity_g,
        origins=origins_obj[0] if origins_obj else None,
        labels=labels_obj,
        quantity_value=quantity_value,
        quantity_unit=quantity_unit,
        notes=notes,
        is_fresh_plant=is_fresh_plant,
        is_in_season=is_in_season,
    )
    return ingredient


async def parse_text(text: str, lang: str) -> list[types.RecipeIngredient]:
    """Parse a text and return a list of ingredients with quantities and eventual modifiers"""
    # normalize the language code (eg. "fr-FR" or "fr_FR" to "fr"), as the OFF
    # ingredient parsing API only accepts 2-letter language codes
    lang = two_letter_lang_code(lang)
    off_ingredients = await off.parse_text(text, lang)
    ingredients = [
        await off_ingredient_to_recipe_ingredient(ingredient, lang)
        for ingredient in off_ingredients
    ]
    return ingredients


def _merge_labels(
    existing: list[types.TaxonomyItem],
    extra: list[types.TaxonomyItem],
) -> list[types.TaxonomyItem]:
    """Merge two label lists, deduplicating by taxonomy id or normalized label.

    Checking both the id and the normalized label prevents a free-text label
    from duplicating the same taxonomy label detected by OFF.
    """
    seen_ids: set[str] = set()
    seen_labels: set[str] = set()
    merged: list[types.TaxonomyItem] = []
    for item in [*existing, *extra]:
        label_key = csv_parse.normalize_value(item.label)
        if (item.id is not None and item.id in seen_ids) or label_key in seen_labels:
            continue
        if item.id is not None:
            seen_ids.add(item.id)
        seen_labels.add(label_key)
        merged.append(item)
    return merged


async def parse_ean_csv(text: str, lang: str) -> types.RecipeParseEanCsvResponse:
    """Import recipe ingredients from EAN, product count and/or grams CSV."""
    lang = two_letter_lang_code(lang)
    rows = csv.reader(text.splitlines(), delimiter=";")

    product_cache: dict[str, dict | None] = {}
    ingredients: list[types.RecipeIngredientInput] = []

    for row_number, row in enumerate(rows, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue

        if len(row) > 3:
            raise exceptions.CsvParseError("csv.errors.invalid_format")

        row = row + [""] * (3 - len(row))
        ean, quantity_text, grams_text = [cell.strip() for cell in row]

        if not ean.isdigit():
            raise exceptions.CsvParseError("csv.errors.invalid_format")

        if not quantity_text and not grams_text:
            raise exceptions.CsvParseError("csv.errors.invalid_format")

        try:
            quantity = float(quantity_text) if quantity_text else None
            grams = float(grams_text) if grams_text else None
        except ValueError:
            raise exceptions.CsvParseError("csv.errors.invalid_format")

        if (quantity is not None and quantity <= 0) or (grams is not None and grams <= 0):
            raise exceptions.CsvParseError("csv.errors.invalid_format")

        if ean not in product_cache:
            product_cache[ean] = await off.get_product_by_barcode(ean)

        product = product_cache[ean]
        if not product:
            raise exceptions.CsvParseError("csv.errors.product_not_found")

        if quantity is not None:
            product_quantity = product.get("product_quantity")
            product_unit = product.get("product_quantity_unit")

            if product_quantity is None or product_unit != "g":
                raise exceptions.CsvParseError("csv.errors.invalid_product_quantity")

            total_grams = quantity * float(product_quantity)
        else:
            if grams is None:
                raise exceptions.CsvParseError("csv.errors.invalid_format")

            total_grams = grams

        off_ingredients = product.get("ingredients") or []
        if not off_ingredients:
            raise exceptions.CsvParseError("csv.errors.no_product_ingredients")

        ingredients_before = len(ingredients)

        for item in off_ingredients:
            ingredient_id = item.get("id")
            if not ingredient_id:
                continue

            percentage = item.get("percent_estimate")
            if percentage is None:
                percentage = item.get("quantity_estimate")

            if percentage is None:
                continue

            try:
                percentage_value = float(str(percentage))
            except (TypeError, ValueError):
                continue

            if percentage_value <= 0:
                continue

            off_item = types.OFFIngredient(
                id=ingredient_id,
                text=item.get("text") or ingredient_id,
            )

            converted_item = await off_ingredient_to_recipe_ingredient(off_item, lang)

            ingredients.append(
                types.RecipeIngredientInput(
                    id=str(uuid.uuid4()),
                    name=converted_item.name,
                    weight=total_grams * percentage_value / 100,
                    codified_ingredient=converted_item.codified_ingredient,
                    labels=converted_item.labels or [],
                    is_fresh_plant=converted_item.is_fresh_plant or False,
                    is_in_season=converted_item.is_in_season or False,
                    origin=converted_item.origins,
                )
            )

        if len(ingredients) == ingredients_before:
            raise exceptions.CsvParseError("csv.errors.no_product_ingredients")

    if not ingredients:
        raise exceptions.CsvParseError("csv.errors.no_ingredients_parsed")

    return types.RecipeParseEanCsvResponse(ingredients=ingredients)


async def parse_csv(text: str, lang: str) -> types.RecipeParseCsvResponse:
    """Parse pasted spreadsheet data into the same ingredients as ``parse_text``.

    The pasted table is detected and assembled into one textual ingredient
    line per row (see :mod:`api.csv_parse`), then parsed in a single OFF call.
    Parsed ingredients are aligned with the table rows by index. Explicit
    label columns are merged with OFF-detected labels; an explicit origin
    column overrides the OFF-detected origin.

    :raises exceptions.CsvParseError: when the paste cannot be used.
    """
    lang = two_letter_lang_code(lang)
    plan = await csv_parse.detect_and_assemble(text, lang)

    ingredients = await parse_text(plan.assembled_text, lang)
    if not ingredients:
        raise exceptions.CsvParseError("csv.errors.no_ingredients_parsed")

    if len(ingredients) > len(plan.rows):
        plan.warnings.append(
            types.Note(
                id="csv.warnings.extra_ingredients",
                params={"count": len(ingredients) - len(plan.rows)},
            )
        )
    elif len(ingredients) < len(plan.rows):
        missing_rows = [row.row_number for row in plan.rows[len(ingredients) :]]
        plan.warnings.append(
            types.Note(
                id="csv.warnings.missing_ingredients",
                params={
                    "count": len(missing_rows),
                    "rows": ", ".join(str(row) for row in missing_rows),
                },
            )
        )

    aligned_ingredients = ingredients[: len(plan.rows)]
    for index, (row, ingredient) in enumerate(zip(plan.rows, aligned_ingredients)):
        # Origins and labels are overlaid from the dedicated table columns.
        origins = row.origin if row.origin is not None else ingredient.origins
        labels = _merge_labels(ingredient.labels or [], row.labels)
        updates: dict = {"origins": origins, "labels": labels}
        # Unlike free text, a table has an explicit ingredient column so it replaces OFF's text.
        if row.ingredient.strip():
            updates["name"] = row.ingredient
        changed = (
            updates["origins"] is not ingredient.origins
            or updates["labels"] != ingredient.labels
            or ("name" in updates and updates["name"] != ingredient.name)
        )
        if changed:
            aligned_ingredients[index] = ingredient.model_copy(update=updates)

    detection = types.CsvDetection(
        separator=plan.separator,
        has_header=plan.has_header,
        row_count=plan.row_count,
        sample_size=plan.sample_size,
        columns=[
            types.CsvColumn(
                index=column.index,
                header=column.header,
                role=types.CsvColumnRole(column.role) if column.role else None,
                confidence=column.confidence,
            )
            for column in plan.columns
        ],
        warnings=plan.warnings,
    )
    return types.RecipeParseCsvResponse(
        ingredients=aligned_ingredients,
        detection=detection,
    )


@async_lru_cache(maxsize=200)
async def _get_origins_entries(lang: str) -> off.TaxonomyLangLabelType:
    """Internal version of get_origins that caches the result for a given language code"""
    origins_taxonomy = await off.get_origins_taxonomy()
    # only keep origins that have bonus/malus
    epi_modifiers = await score_data.get_epi_modifiers()
    origins = {origin for origin in origins_taxonomy.iter_nodes() if origin.id in epi_modifiers}
    # add children
    for origin in list(origins):
        origins.update(origin.get_children_hierarchy())
    # verify all origins are included
    missing_origins = set(epi_modifiers.keys()) - {origin.id for origin in origins}
    if missing_origins:
        # log a warning
        logger.warning(f"Missing origins in taxonomy: {missing_origins}")
    # sort by id for predictable order
    origins_list = off.taxonomy_lang_label_and_synonyms(lang, origins)
    origins_list.sort(key=lambda x: x[0])
    return origins_list


async def get_origins(lang: str, include_synonyms: bool = False) -> list[types.Origin]:
    """Get the list of origins available in the database

    Note: as the list is not too big, we let clients handle suggestions to users
    """
    lang = two_letter_lang_code(lang)
    origins = await _get_origins_entries(lang)
    return [
        types.Origin(
            id=origin_id, label=origin_label, synonyms=origin_synonyms if include_synonyms else None
        )
        for origin_id, origin_label, origin_synonyms, _ in origins
    ]


ALL_GREEN_SCORE_LABELS = set(label for label in score_data.LABELS_BONUS.keys())


@async_lru_cache(maxsize=200)
async def _get_labels_entries(lang: str) -> off.TaxonomyLangLabelType:
    """Internal version of get_labels that caches the result for a given language code"""
    labels_taxonomy = await off.get_labels_taxonomy()
    all_labels = labels_taxonomy.iter_nodes()
    filtered_labels = {label for label in all_labels if label.id in ALL_GREEN_SCORE_LABELS}
    # add children of relevant labels
    for label in list(filtered_labels):
        filtered_labels.update(label.get_children_hierarchy())
    # verify all green score labels are included
    missing_labels = ALL_GREEN_SCORE_LABELS - {label.id for label in filtered_labels}
    if missing_labels:
        # log a warning
        logger.warning(f"Missing green-score relevant labels in taxonomy: {missing_labels}")
    labels_list = off.taxonomy_lang_label_and_synonyms(lang, filtered_labels)
    # sort by id for predictable order
    labels_list.sort(key=lambda x: x[0])
    return labels_list


async def get_labels(lang: str, include_synonyms: bool = False) -> list[types.Label]:
    """Get the list of labels relevant for green-score computation

    The list is filtered to only include labels that impact the green-score
    """
    lang = two_letter_lang_code(lang)
    _labels = await _get_labels_entries(lang)
    return [
        types.Label(
            id=label_id, label=label_label, synonyms=label_synonyms if include_synonyms else None
        )
        for label_id, label_label, label_synonyms, _ in _labels
    ]


@async_lru_cache(maxsize=200)
async def get_countries_entries(lang: str) -> off.TaxonomyLangLabelType:
    """Internal version of get_countries that caches the result for a given language code"""
    countries_taxonomy = await off.get_countries_taxonomy()
    all_countries = countries_taxonomy.iter_nodes()
    origins_by_country_code = await off.origins_by_country_code()
    country_ids = set(origins_by_country_code.values())
    filtered_countries = {country for country in all_countries if country.id in country_ids}
    # verify all green score countries are included
    missing_countries = country_ids - {country.id for country in filtered_countries}
    if missing_countries:
        # log a warning
        logger.warning(f"Missing green-score relevant countries in taxonomy: {missing_countries}")
    countries_list = off.taxonomy_lang_label_and_synonyms(
        lang, filtered_countries, "country_code_2"
    )
    # sort by id for predictable order
    countries_list.sort(key=lambda x: x[0])
    return countries_list


async def get_countries(lang: str, include_synonyms: bool = False) -> list[types.Country]:
    """Get the list of countries relevant for green-score computation

    The list is filtered to only include labels that impact the green-score
    """
    lang = two_letter_lang_code(lang)
    _countries = await get_countries_entries(lang)
    return [
        types.Country(
            id=country_id,
            label=country_label,
            synonyms=country_synonyms if include_synonyms else None,
            country_code=country_code_2.upper() if country_code_2 else None,
        )
        for country_id, country_label, country_synonyms, (country_code_2,) in _countries
    ]


# Per-ingredient entry returned by the cached lookup:
# (taxonomy id, localized label, localized synonyms, has_ef_score).
# ``has_ef_score`` is True when the ingredient resolves (via its node and
# parents) to an Agribalyse row carrying a non-empty EF score — i.e. it is
# scorable in the green-score computation (see api.score.gather_ef_metrics).
IngredientEntry = tuple[str, str, list[str] | None, bool, bool | None, bool | None]


def get_seasonality_info(node) -> tuple[bool | None, bool | None]:
    """Extract seasonality and fresh plant status from a taxonomy node"""
    is_fresh_plant = None
    is_in_season = None

    for ancestor in off._node_chain(node):
        months_csv = off._property_value(ancestor, "season_in_country_fr")
        if months_csv:
            # we have a seasonality, we consider it's a plant
            is_fresh_plant = True

            current_month = datetime.date.today().month
            season_months = [int(m) for m in months_csv.split(",") if m.isdecimal()]
            is_in_season = current_month in season_months
            break

    return is_fresh_plant, is_in_season


@async_lru_cache(maxsize=200)
async def _get_ingredients_entries(lang: str) -> list[IngredientEntry]:
    """Internal version of get_ingredients that caches the result for a given language code.

    Each ingredient is resolved to an Agribalyse row (searching the node then
    its parents, like the green-score computation) so the returned entries carry
    a ``has_ef_score`` flag telling whether the ingredient can be scored.
    """
    ingredients_taxonomy = await off.get_ingredients_taxonomy()
    raw_entries = off.taxonomy_lang_label_and_synonyms(lang, ingredients_taxonomy.iter_nodes())
    entries: list[IngredientEntry] = []
    for ingredient_id, label, synonyms, _ in raw_entries:
        node = ingredients_taxonomy[ingredient_id]
        _, _, row = agribalyse.find_agribalyse_row(node)
        # An ingredient is scorable only when it matches an Agribalyse row AND
        # that row carries a score
        has_ef_score = bool(row and row.get("score"))

        is_fresh_plant, is_in_season = get_seasonality_info(node)

        entries.append((ingredient_id, label, synonyms, has_ef_score, is_fresh_plant, is_in_season))
    # sort by id for predictable order
    entries.sort(key=lambda x: x[0])
    return entries


async def get_ingredients(
    lang: str, include_synonyms: bool = False
) -> list[types.SuggestedIngredient]:
    """Get the list of ingredients relevant for green-score computation."""
    lang = two_letter_lang_code(lang)
    _ingredients = await _get_ingredients_entries(lang)
    return [
        types.SuggestedIngredient(
            id=ingredient_id,
            label=ingredient_label,
            synonyms=ingredient_synonyms if include_synonyms else None,
            has_ef_score=has_ef_score,
            is_fresh_plant=is_fresh_plant,
            is_in_season=is_in_season,
        )
        for ingredient_id, ingredient_label, ingredient_synonyms, has_ef_score, is_fresh_plant, is_in_season in _ingredients
    ]


async def suggest_scored_ingredient(
    lang: str, include_synonyms: bool, taxonomy_id: str
) -> list[types.ScoredIngredient]:
    """Suggest scored ingredient alternatives for a taxonomy id.

    Walks down the ingredients taxonomy from the node matching ``taxonomy_id``
    and returns the nodes that resolve to an Agribalyse row, as a list of
    ingredients (same structure as :func:`get_ingredients`) each annotated with
    its Agribalyse row code.

    Returns an empty list when the taxonomy id is unknown or no descendant
    resolves to an Agribalyse row.
    """
    lang = two_letter_lang_code(lang)
    ingredients_taxonomy = await off.get_ingredients_taxonomy()
    node = ingredients_taxonomy[taxonomy_id] if taxonomy_id in ingredients_taxonomy else None
    if node is None:
        return []

    suggestions = agribalyse.suggest_scored_ingredient(node)
    if not suggestions:
        return []

    # Resolve localized labels/synonyms for the matched nodes in one pass.
    labels = off.taxonomy_lang_label_and_synonyms(lang, [n for n, _ in suggestions])
    code_by_id = {n.id: code for n, code in suggestions}
    return [
        types.ScoredIngredient(
            id=ingredient_id,
            label=ingredient_label,
            synonyms=ingredient_synonyms if include_synonyms else None,
            agribalyse_code=code_by_id[ingredient_id],
        )
        for ingredient_id, ingredient_label, ingredient_synonyms, _ in labels
    ]


async def warmup(lang: str) -> None:
    """Pre-populate the per-language taxonomy views for ``lang``.

    Each view (origins, labels, countries, ingredients) is memoized per language
    code, so warming them removes the first-request latency for that language.
    The four calls are independent of each other and run concurrently.
    """
    # Lazy import breaks the otherwise circular dependency with api.warmup.
    from api.warmup import gather_warmup

    await gather_warmup(
        lang,
        {
            "recipes._get_origins_entries": _get_origins_entries(lang),
            "recipes._get_labels_entries": _get_labels_entries(lang),
            "recipes.get_countries_entries": get_countries_entries(lang),
            "recipes._get_ingredients_entries": _get_ingredients_entries(lang),
        },
    )
