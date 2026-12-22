"""Calls to openfoodfacts API"""

from typing import Iterable, Optional

import asyncio

from async_lru import alru_cache as async_cache
import openfoodfacts
import openfoodfacts.api as off_api_module
import openfoodfacts.taxonomy as taxonomy

import api.exceptions as exceptions
import api.types as types
from api.types import OFFEnvironmentalImpactResponse, OFFIngredient
from api.settings import OpenFoodFactsEnvironments, get_settings

USER_AGENT = "Score-my-recipe - openfoodfacts"


def off_env_setting(off_env: OpenFoodFactsEnvironments) -> openfoodfacts.Environment:
    """Get the corresponding openfoodfacts.Environment for the given OpenFoodFactsEnvironments enum value."""
    if off_env == OpenFoodFactsEnvironments.STAGING:
        return openfoodfacts.Environment.net
    else:
        return openfoodfacts.Environment.org


def _off_credentials() -> tuple[Optional[str], Optional[str]]:
    """The OFF ``(username, password)`` credentials, when both are configured.

    The SDK requires them together (see ``APIConfig.check_credentials``) and
    injects them into the JSON body of write requests (as the OFF API expects).
    We only return them when both are set, so an unconfigured server does not
    fail on startup; the authenticated call then simply fails later.
    """
    settings = get_settings()
    if settings.off_user and settings.off_password:
        return settings.off_user, settings.off_password
    return None, None


_off_user, _off_password = _off_credentials()
off_api = openfoodfacts.API(
    user_agent=USER_AGENT,
    version="v3",
    environment=off_env_setting(get_settings().openfoodfacts_env),
    username=_off_user,
    password=_off_password,
)


async def parse_text(text: str, lang: str) -> list[OFFIngredient]:
    """Parse a text and return a list of ingredients"""
    # TODO: handle RuntimeError case
    # useful example if you want to test the parsing API with curl:
    # ```bash
    # curl -X PATCH "https://world.openfoodfacts.net/api/v3/product/test" \
    #     -H "User-Agent: test parsing" \
    #     --cookie "session=" \
    #     -H "Content-Type: application/json" \
    #     -d '{
    #         "lc": "fr",
    #         "cc": "fr",
    #         "fields": "ingredients",
    #         "product": {
    #         "ingredients_text_fr": "2 œuf, 2kg de patates bio et vegan de france, 300ml de lait, 20g de tomate concentrée, persil"
    #         }
    #     }'
    # ```
    # TODO: change openfoodfacts package to be able to use async ?
    ingredients_data = await asyncio.to_thread(off_api.product.parse_ingredients, text, lang)
    return [OFFIngredient(**ingredient) for ingredient in ingredients_data]


# The product services we ask OFF for: extend the ingredients (adds taxonomy,
# ciqual and ecobalyse matches we may use later), estimate their percentages
# (required by ecobalyse) and estimate the environmental impact.
ENVIRONMENTAL_IMPACT_SERVICES = [
    "extend_ingredients",
    "estimate_ingredients_percent",
    "estimate_environmental_impact",
]
ENVIRONMENTAL_IMPACT_FIELDS = ["ingredients", "environmental_impact", "misc_tags"]


def product_service_ingredient(ingredient: types.RecipeIngredientInput) -> dict:
    """Build one ``product.ingredients[]`` entry for the ``product_services`` call.

    We send taxonomy ids when the ingredient is matched, and fall back to the
    free-text name otherwise: OFF cannot match it, but still counts its mass
    towards the coverage (so a recipe mostly of unmatched ingredients is
    correctly skipped). Labels and origins are dropped when not in a taxonomy.
    """
    codified = ingredient.codified_ingredient
    entry: dict = {
        "id": codified.id if codified is not None else ingredient.name,
        "quantity_g": ingredient.weight,
    }
    label_ids = [label.id for label in ingredient.labels if label.id is not None]
    if label_ids:
        entry["labels"] = ",".join(label_ids)
    if ingredient.origin is not None and ingredient.origin.id is not None:
        entry["origins"] = ingredient.origin.id
    return entry


def build_environmental_impact_body(
    ingredients: list[types.RecipeIngredientInput],
    total_mass_g: float,
    packaging: list[types.RecipePackagingInput] | None = None,
) -> dict:
    """Build the JSON body of the OFF product_services call."""
    product = {
        "lc": "en",
        "product_quantity": total_mass_g,
        "product_quantity_unit": "g",
        "ingredients": [product_service_ingredient(i) for i in ingredients],
    }

    if packaging:
        product["packagings"] = [
            {
                key: value
                for key, value in {
                    "number_of_units": item.number_of_units,
                    "shape": item.shape,
                    "material": item.material,
                    "recycling": item.recycling,
                    "quantity_per_unit": item.quantity_per_unit,
                    "weight_measured": item.weight_measured,
                }.items()
                if value is not None
            }
            for item in packaging
        ]

    return {
        "lc": "en",
        "services": ENVIRONMENTAL_IMPACT_SERVICES,
        "fields": ENVIRONMENTAL_IMPACT_FIELDS,
        "product": product,
    }


async def get_environmental_impact(
    ingredients: list[types.RecipeIngredientInput],
    total_mass_g: float,
    packaging: list[types.RecipePackagingInput] | None = None,
) -> tuple[OFFEnvironmentalImpactResponse, dict]:
    """Like :func:`get_environmental_impact`, also returning OFF's raw JSON.

    The second item is the response body exactly as decoded from OFF,
    so callers can expose it for debugging.
    """
    url = f"{off_api.product.base_url}/api/v3/product_services"
    body = build_environmental_impact_body(ingredients, total_mass_g, packaging)

    def _call() -> dict:
        """Send the blocking request through the SDK and return the decoded JSON.

        ``send_json_post_request`` returns the raw ``requests.Response`` (with
        the credentials injected by the SDK) and raises on non-2xx.
        """
        response = off_api_module.send_json_post_request(url, body, off_api.api_config)
        # ``None`` is only returned when ``return_none_on_404`` is set (we don't).
        if response is None:
            raise RuntimeError("OFF returned no response")
        return response.json()

    try:
        data = await asyncio.to_thread(_call)
    except Exception as e:  # noqa: BLE001 - network/HTTP/auth errors are varied
        raise exceptions.FrImpactOFFError(f"environmental impact request failed: {e}") from e

    try:
        result = OFFEnvironmentalImpactResponse(**data)
    except Exception as e:  # noqa: BLE001 - OFF may return an unexpected shape
        raise exceptions.FrImpactOFFError(
            f"environmental impact response could not be parsed: {e}"
        ) from e
    if result.errors:
        raise exceptions.FrImpactOFFError(
            "environmental impact request returned errors: "
            + "; ".join(str(error) for error in result.errors)
        )
    return result, data


# type helper, we first have the id, then the label, then the synonyms,
# then any additional properties
TaxonomyLangLabelType = list[tuple[str, str, list[str], list[Optional[str]]]]


def taxonomy_lang_label_and_synonyms(
    lang: str,
    entries: Iterable[taxonomy.TaxonomyNode],
    *properties: str,
) -> TaxonomyLangLabelType:
    """Get the list of (id, label, synonyms) for a given language from a list of
    taxonomy entries.

    Both label and synonyms fall back to the "xx" (neutral) language then to
    english if they are not available in the requested language.
    """
    result: TaxonomyLangLabelType = []
    for entry in entries:
        label = entry.names.get(lang, entry.names.get("xx", entry.names.get("en", entry.id)))
        synonyms = entry.synonyms.get(lang, entry.synonyms.get("xx", entry.synonyms.get("en", [])))
        property_values = [_property_value(entry, prop) for prop in properties]
        data = (entry.id, label, synonyms, property_values)
        result.append(data)
    return result


def _node_label(node: "taxonomy.TaxonomyNode", lang: str) -> str:
    """Localized label of a taxonomy node, with the same language fallback as
    :func:`taxonomy_lang_label_and_synonyms` (``lang`` -> ``xx`` -> ``en`` -> id)."""
    return node.names.get(lang, node.names.get("xx", node.names.get("en", node.id)))


@async_cache(maxsize=200)
async def localized_origin_label(lang: str, origin_id: str) -> Optional[str]:
    """Localized label of an origin id (e.g. ``"en:france"``), ``None`` if unknown."""
    origins_taxonomy = await get_origins_taxonomy()
    node = origins_taxonomy[origin_id]
    return _node_label(node, lang) if node is not None else None


@async_cache(maxsize=200)
async def localized_ingredient_label(lang: str, ingredient_id: str) -> Optional[str]:
    """Localized label of an ingredient id (e.g. ``"en:apple"``), ``None`` if unknown."""
    ingredients_taxonomy = await get_ingredients_taxonomy()
    node = ingredients_taxonomy[ingredient_id]
    return _node_label(node, lang) if node is not None else None


@async_cache(maxsize=200)
async def localized_label_label(lang: str, label_id: str) -> Optional[str]:
    """Localized label of a label id (e.g. ``"en:eu-organic"``), ``None`` if unknown."""
    labels_taxonomy = await get_labels_taxonomy()
    node = labels_taxonomy[label_id]
    return _node_label(node, lang) if node is not None else None


@async_cache(maxsize=200)
async def localized_country_label(lang: str, country_code: str) -> Optional[str]:
    """Localized name of a country given its ISO-2 code (e.g. ``"FR"``).

    The distance note stores the country as an ISO-2 code (like the green-score
    request), not an origin taxonomy id. We map it to the matching country origin
    (``origins_by_country_code``) and reuse the origin label for consistency.
    Returns ``None`` when the code is unknown.
    """
    origin_id = (
        (await origins_by_country_code()).get(country_code.upper()) if country_code else None
    )
    if origin_id is None:
        return None
    return await localized_origin_label(lang, origin_id)


@async_cache(maxsize=1)
async def get_origins_taxonomy() -> taxonomy.Taxonomy:
    """Get the origins taxonomy from Open Food Facts API"""
    origins_taxonomy = await asyncio.to_thread(
        taxonomy.get_taxonomy,
        taxonomy.TaxonomyType.origin,
        cache_dir=get_settings().cache_dir,
    )
    return origins_taxonomy



@async_cache(maxsize=1)
async def get_packaging_materials_taxonomy() -> taxonomy.Taxonomy:
    """Get the packaging materials taxonomy from Open Food Facts."""
    from openfoodfacts import Flavor
    from openfoodfacts.utils import URLBuilder, download_file, should_download_file

    environment = off_env_setting(get_settings().openfoodfacts_env)
    url = f"{URLBuilder.static(Flavor.off, environment)}/data/taxonomies/packaging_materials.full.json"
    cache_dir = get_settings().cache_dir
    taxonomy_path = cache_dir / "off-packaging-materials.json"

    def _load_or_download() -> taxonomy.Taxonomy:
        if not should_download_file(url, taxonomy_path, force_download=False, download_newer=False):
            return taxonomy.Taxonomy.from_path(taxonomy_path)
        cache_dir.mkdir(parents=True, exist_ok=True)
        download_file(url, taxonomy_path)
        return taxonomy.Taxonomy.from_path(taxonomy_path)

    return await asyncio.to_thread(_load_or_download)


@async_cache(maxsize=1)
async def get_packaging_shapes_taxonomy() -> taxonomy.Taxonomy:
    """Get the packaging shapes taxonomy from Open Food Facts."""
    from openfoodfacts import Flavor
    from openfoodfacts.utils import URLBuilder, download_file, should_download_file

    environment = off_env_setting(get_settings().openfoodfacts_env)
    url = f"{URLBuilder.static(Flavor.off, environment)}/data/taxonomies/packaging_shapes.full.json"
    cache_dir = get_settings().cache_dir
    taxonomy_path = cache_dir / "off-packaging-shapes.json"

    def _load_or_download() -> taxonomy.Taxonomy:
        if not should_download_file(url, taxonomy_path, force_download=False, download_newer=False):
            return taxonomy.Taxonomy.from_path(taxonomy_path)
        cache_dir.mkdir(parents=True, exist_ok=True)
        download_file(url, taxonomy_path)
        return taxonomy.Taxonomy.from_path(taxonomy_path)

    return await asyncio.to_thread(_load_or_download)


@async_cache(maxsize=1)
async def get_units_taxonomy() -> taxonomy.Taxonomy:
    """Get the units taxonomy from Open Food Facts API.
    The units taxonomy is not (yet) exposed as a TaxonomyType by the
    openfoodfacts SDK, so we download and cache it manually.
    """
    from openfoodfacts import Flavor
    from openfoodfacts.utils import URLBuilder, download_file, should_download_file

    environment = off_env_setting(get_settings().openfoodfacts_env)
    url = f"{URLBuilder.static(Flavor.off, environment)}/data/taxonomies/units.full.json"
    cache_dir = get_settings().cache_dir
    taxonomy_path = cache_dir / "off-unit.json"

    def _load_or_download() -> taxonomy.Taxonomy:
        if not should_download_file(
            url, taxonomy_path, force_download=False, download_newer=False
        ):
            return taxonomy.Taxonomy.from_path(taxonomy_path)
        cache_dir.mkdir(parents=True, exist_ok=True)
        download_file(url, taxonomy_path)
        return taxonomy.Taxonomy.from_path(taxonomy_path)

    return await asyncio.to_thread(_load_or_download)

@async_cache(maxsize=1)
async def get_labels_taxonomy() -> taxonomy.Taxonomy:
    """Get the labels taxonomy from Open Food Facts API"""
    labels_taxonomy = await asyncio.to_thread(
        taxonomy.get_taxonomy,
        taxonomy.TaxonomyType.label,
        cache_dir=get_settings().cache_dir,
    )
    return labels_taxonomy


@async_cache(maxsize=1)
async def get_countries_taxonomy() -> taxonomy.Taxonomy:
    """Get the countries taxonomy from Open Food Facts API"""
    countries_taxonomy = await asyncio.to_thread(
        taxonomy.get_taxonomy, taxonomy.TaxonomyType.country, cache_dir=get_settings().cache_dir
    )
    return countries_taxonomy


@async_cache(maxsize=1)
async def get_languages_taxonomy() -> taxonomy.Taxonomy:
    """Get the languages taxonomy from Open Food Facts API"""
    languages_taxonomy = await asyncio.to_thread(
        taxonomy.get_taxonomy, taxonomy.TaxonomyType.language, cache_dir=get_settings().cache_dir
    )
    return languages_taxonomy


def _node_chain(node: taxonomy.TaxonomyNode) -> list[taxonomy.TaxonomyNode]:
    """Return the node followed by all its parents (closest first)."""
    return [node, *node.get_parents_hierarchy()]


def _property_value(node: taxonomy.TaxonomyNode, prop: str) -> Optional[str]:
    """Read a code property from a taxonomy node.

    Taxonomy properties are stored as language -> value dicts (e.g.
    `{"en": "25525"}`); we return the value, preferring English then any.
    """
    raw = node.properties.get(prop)
    if raw is None:
        return None
    if isinstance(raw, dict):
        value = raw.get("en") or next(iter(raw.values()), None)
        return str(value) if value is not None else None
    return str(raw)


def _walk_up_numeric_property(nodes: Iterable[taxonomy.TaxonomyNode], prop: str) -> Optional[float]:
    """Read a numeric property from a node chain, returning the first match.

    Walks ``nodes`` (closest first, as produced by :func:`_node_chain`)
    and returns the property as a positive float from the first node that
    defines it. Returns ``None`` when no node in the chain has a parseable
    positive value.
    """
    for node in nodes:
        raw = _property_value(node, prop)
        if raw is None:
            continue
        try:
            value = float(raw)
        except (ValueError, TypeError):
            continue
        if value > 0:
            return value
    return None


@async_cache(maxsize=1)
async def origins_by_country_code() -> dict[str, str]:
    """Get a dict mapping 2-letter country codes to the corresponding origin id

    We also add children
    """
    origins_taxonomy = await get_origins_taxonomy()
    values = [
        (origin, _property_value(origin, "country_code_2"))
        for origin in origins_taxonomy.iter_nodes()
    ]
    country_to_origins = {
        country_code.upper(): origin for origin, country_code in values if country_code
    }
    return {country_code: origin.id for country_code, origin in country_to_origins.items()}


@async_cache(maxsize=1)
async def origin_to_country_origin() -> dict[str, str]:
    """Get a dict mapping origin id to the corresponding country origin id"""
    country_origins = await origins_by_country_code()
    result = {origin_id: origin_id for origin_id in country_origins.values()}
    # add children
    origins_taxonomy = await get_origins_taxonomy()
    for origin_id in list(result.keys()):
        try:
            origin_node = origins_taxonomy[origin_id]
        except KeyError:
            continue
        for child in origin_node.get_children_hierarchy():
            result[child.id] = origin_id
    return result


@async_cache(maxsize=1)
async def languages_by_code() -> dict[str, str]:
    languages_taxonomy = await get_languages_taxonomy()
    _iter = (
        (_property_value(node, "language_code_2"), node.id)
        for node in languages_taxonomy.iter_nodes()
    )
    return {code: node_id for code, node_id in _iter if code is not None}


async def warmup(lang: str) -> None:
    """Pre-populate the lang-independent OpenFoodFacts caches.

    ``lang`` is accepted for a uniform warmup signature but ignored: all caches
    here are language-independent. The calls are split in dependency phases so
    derived caches (``origins_by_country_code``, ``origin_to_country_origin``,
    ``languages_by_code``) run only after the taxonomies they rely on.

    Independent calls within a phase run concurrently via :func:`gather_warmup`,
    and each call is individually fault-tolerant (see ``api.warmup``).
    """
    # Lazy import breaks the otherwise circular dependency with api.warmup
    # (this module is imported by api.warmup at load time).
    from api.warmup import gather_warmup

    # Phase 1: independent leaf taxonomy fetches (each downloads once).
    await gather_warmup(
        lang,
        {
            "off.get_origins_taxonomy": get_origins_taxonomy(),
            "off.get_ingredients_taxonomy": get_ingredients_taxonomy(),
            "off.get_units_taxonomy": get_units_taxonomy(),
            "off.get_labels_taxonomy": get_labels_taxonomy(),
            "off.get_countries_taxonomy": get_countries_taxonomy(),
            "off.get_languages_taxonomy": get_languages_taxonomy(),
        },
    )
    # Phase 2: derived caches built from phase-1 taxonomies (independent of each other).
    await gather_warmup(
        lang,
        {
            "off.origins_by_country_code": origins_by_country_code(),
            "off.languages_by_code": languages_by_code(),
        },
    )
    # Phase 3: depends on origins_by_country_code (hence after phase 2).
    await gather_warmup(lang, {"off.origin_to_country_origin": origin_to_country_origin()})
@async_cache(maxsize=1)
async def get_ingredients_taxonomy() -> taxonomy.Taxonomy:
    """Get the ingredients taxonomy from Open Food Facts API."""
    ingredients_taxonomy = await asyncio.to_thread(
        taxonomy.get_taxonomy,
        taxonomy.TaxonomyType.ingredient,
        cache_dir=get_settings().cache_dir,
    )
    return ingredients_taxonomy
