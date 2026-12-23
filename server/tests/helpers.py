"""Shared helpers and mocks for the green-score test suite."""

from contextlib import contextmanager
from typing import Iterable
from unittest.mock import AsyncMock, patch

from openfoodfacts.taxonomy import Taxonomy, TaxonomyNode

from api import types
from api.lang import two_letter_lang_code


# useful constant when computing scores without origins
WORLD_EPI_MODIFIER = -3.0

# useful constant when computing scores for France distance
FRANCE_DISTANCE_MODIFIER = 3


@contextmanager
def patch_language_check(valid_codes: Iterable[str] = ("en", "fr", "es", "it", "de")):
    """Patch ``api.checks.check_language_code`` to accept the given 2-letter codes.

    Mirrors the production check (which normalizes the code to its 2-letter form
    before looking it up in the OFF languages taxonomy) without hitting the
    network: a code is valid iff its normalized 2-letter form is in
    ``valid_codes``. This lets tests control which languages are accepted (and
    reject ``"zz"``) deterministically.
    """
    valid = set(valid_codes)

    async def check_language_code(lang: str) -> bool:
        return two_letter_lang_code(lang) in valid

    with patch(
        "api.checks.check_language_code",
        new_callable=AsyncMock,
        side_effect=check_language_code,
    ) as mock:
        yield mock


# Per-language id -> localized label resolvers used by the note API boundary.
# They are cached per (lang, id), so tests that patch a taxonomy must clear them
# to avoid leaking entries built from a previous (mocked) taxonomy.
_LABEL_RESOLVER_CACHE_NAMES = (
    "localized_origin_label",
    "localized_ingredient_label",
    "localized_label_label",
    "localized_country_label",
    "origins_by_country_code",
)


def _clear_label_resolver_caches() -> None:
    """Clear the ``api.off`` note label resolvers caches."""
    import api.off as off

    for cache_name in _LABEL_RESOLVER_CACHE_NAMES:
        getattr(off, cache_name).cache_clear()


@contextmanager
def patch_ingredients_taxonomy(taxonomy):
    """Patch ``api.off.get_ingredients_taxonomy`` to return ``taxonomy``.

    Also resets the per-ingredient property caches in ``api.units``
    (``_ingredient_average_weight_per_unit``, ``_ingredient_density_g_per_ml``,
    ``_ingredient_is_known`` and ``_ingredient_lang_label_and_synonyms``) so
    each test rebuilds them from the provided (mocked) taxonomy instead of a
    previous run's.
    """
    import api.units as units

    for cache_name in (
        "_ingredient_average_weight_per_unit",
        "_ingredient_density_g_per_ml",
        "_ingredient_is_known",
        "_ingredient_lang_label_and_synonyms",
    ):
        getattr(units, cache_name).cache_clear()
    _clear_label_resolver_caches()
    try:
        with patch("api.off.get_ingredients_taxonomy", new_callable=AsyncMock) as mock_tax:
            mock_tax.return_value = taxonomy
            yield mock_tax
    finally:
        for cache_name in (
            "_ingredient_average_weight_per_unit",
            "_ingredient_density_g_per_ml",
            "_ingredient_is_known",
            "_ingredient_lang_label_and_synonyms",
        ):
            getattr(units, cache_name).cache_clear()
        _clear_label_resolver_caches()


@contextmanager
def patch_units_taxonomy(taxonomy):
    """Patch ``api.off.get_units_taxonomy`` to return ``taxonomy``.

    Also resets the ``units._get_units_entries``, ``units._unit_name_to_id``
    and ``units._unit_symbols`` caches so each test rebuilds the per-language
    views from the provided (mocked) taxonomy instead of a previous run's.
    """
    import api.units as units

    units._get_units_entries.cache_clear()
    units._unit_name_to_id.cache_clear()
    units._unit_symbols.cache_clear()
    try:
        with patch("api.off.get_units_taxonomy", new_callable=AsyncMock) as mock_tax:
            mock_tax.return_value = taxonomy
            yield mock_tax
    finally:
        units._get_units_entries.cache_clear()
        units._unit_name_to_id.cache_clear()
        units._unit_symbols.cache_clear()


def build_mock_units_taxonomy() -> Taxonomy:
    """Build a small units taxonomy mirroring the real OFF units taxonomy.

    Two mass units (``en:gram``, ``en:kilogram``), two volume units
    (``en:cup``, ``en:litre``), one energy unit (``en:kilojoule``, filtered out
    by the g/ml rule) and ``en:piece`` which has no ``standard_unit`` property
    to exercise the optional/omitted case.

    Used by the units tests and the parse_text tests (which need a unit like
    ``"g"`` to resolve to ``en:gram``).
    """
    mock_nodes = [
        create_taxonomy_node(
            id="en:cup",
            names={"en": "cup", "fr": "tasse", "xx": "cup"},
            synonyms={"en": ["cups"], "fr": ["tasses"]},
            properties={"standard_unit": {"en": "ml"}},
        ),
        create_taxonomy_node(
            id="en:litre",
            names={"en": "litre", "fr": "litre", "xx": "l"},
            synonyms={"en": ["litres"], "fr": ["litres"]},
            properties={"standard_unit": {"en": "ml"}},
        ),
        create_taxonomy_node(
            id="en:gram",
            names={"en": "gram", "fr": "gramme", "xx": "g"},
            synonyms={"en": ["g", "grams"], "fr": ["g", "grammes"]},
            properties={"standard_unit": {"en": "g"}},
        ),
        create_taxonomy_node(
            id="en:kilogram",
            names={"en": "kilogram", "fr": "kilogramme", "xx": "kg"},
            synonyms={"en": ["kg", "kilograms"], "fr": ["kg", "kilogrammes"]},
            properties={"standard_unit": {"en": "g"}},
        ),
        create_taxonomy_node(
            id="en:kilojoule",
            names={"en": "kilojoule", "fr": "kilojoule", "xx": "kj"},
            synonyms={"en": ["kilojoules"], "fr": ["kilojoules"]},
            properties={"standard_unit": {"en": "kJ"}},
        ),
        # no standard_unit property: must default to None (and be omitted by the API)
        create_taxonomy_node(
            id="en:piece",
            names={"en": "piece", "fr": "pièce", "xx": "piece"},
            synonyms={"en": ["pieces"], "fr": ["pièces"]},
        ),
    ]
    return create_taxonomy(mock_nodes)


@contextmanager
def patch_labels_taxonomy(taxonomy):
    """Patch ``api.off.get_labels_taxonomy`` to return ``taxonomy``.

    Also resets the ``labels_bonus_full`` cache so each test rebuilds the bonus
    table from the provided (mocked) taxonomy.
    """
    import api.score as score

    score.labels_bonus_full.cache_clear()
    _clear_label_resolver_caches()
    try:
        with patch("api.off.get_labels_taxonomy", new_callable=AsyncMock) as mock_tax:
            mock_tax.return_value = taxonomy
            yield mock_tax
    finally:
        score.labels_bonus_full.cache_clear()
        _clear_label_resolver_caches()


@contextmanager
def patch_origins_taxonomy(taxonomy):
    """Patch ``api.off.get_origins_taxonomy`` to return ``taxonomy``.

    Also resets the ``get_epi_modifiers`` cache so each test rebuilds the
    modifiers table using the provided (mocked) taxonomy.
    """
    import api.score_data as score_data

    score_data.get_epi_modifiers.cache_clear()
    _clear_label_resolver_caches()
    try:
        with patch("api.off.get_origins_taxonomy", new_callable=AsyncMock) as mock_tax:
            mock_tax.return_value = taxonomy
            yield mock_tax
    finally:
        score_data.get_epi_modifiers.cache_clear()
        _clear_label_resolver_caches()


@contextmanager
def patch_epi_modifiers(modifiers: dict[str, float]):
    """Patch ``api.score_data.get_epi_modifiers`` to return ``modifiers``.

    Also resets the ``get_epi_modifiers`` cache so each test rebuilds the
    modifiers from the provided (mocked) mapping.
    """
    import api.score_data as score_data

    score_data.get_epi_modifiers.cache_clear()
    try:
        with patch("api.score_data.get_epi_modifiers", new_callable=AsyncMock) as mock_mods:
            mock_mods.return_value = modifiers
            yield mock_mods
    finally:
        score_data.get_epi_modifiers.cache_clear()


def create_taxonomy_node(
    id: str,
    properties: dict | None = None,
    names: dict[str, str] | None = None,
    synonyms: dict[str, list[str]] | None = None,
    parents: list[TaxonomyNode] | None = None,
    children: list[TaxonomyNode] | None = None,
) -> TaxonomyNode:
    """Build a real ``TaxonomyNode`` with a test-friendly constructor.

    Wraps ``openfoodfacts.taxonomy.TaxonomyNode`` so that the parent/child
    hierarchy methods (``get_parents_hierarchy``, ``get_children_hierarchy`` …)
    used by the production code come from the library itself.

    :param id: the node identifier (e.g. ``"en:apple"``)
    :param properties: optional properties dict stored on the node
    :param parents: optional direct parents; wired up via ``add_parents`` so
        that the ``children`` back-reference is set automatically
    :param children: optional direct children; each child gets ``self`` added
        as a parent
    """
    node = TaxonomyNode(
        identifier=id,
        names=names or {},
        synonyms=synonyms or None,
        properties=properties or {},
    )
    if parents:
        node.add_parents(parents)
    if children:
        for child in children:
            child.add_parents([node])
    return node


def create_taxonomy(nodes: list[TaxonomyNode] | dict[str, TaxonomyNode]) -> Taxonomy:
    """Build a real ``Taxonomy`` pre-populated with ``nodes``.

    The returned object supports ``in``, ``[…]`` indexing and ``iter_nodes``
    exactly like a taxonomy fetched from OpenFoodFacts.
    """
    taxonomy = Taxonomy()
    if isinstance(nodes, list):
        nodes = {node.id: node for node in nodes}
    for key, node in nodes.items():
        taxonomy.add(key, node)
    return taxonomy


def build_label_obj(id_: str, label: str | None = None) -> types.TaxonomyItem:
    """Build a ``TaxonomyItem`` representing an ingredient label."""
    return types.TaxonomyItem(id=id_, label=label or id_, is_in_taxonomy=True)


def build_ingredient_dict(
    id_: str,
    name: str,
    taxonomy_id: str | None = None,
    labels: list[str] | None = None,
    origin: str | None = None,
) -> dict:
    """Build a frontend-shaped (camelCase) ingredient JSON object.

    :param origin: optional origin taxonomy id (e.g. ``"en:france"``)
    """
    return {
        "id": id_,
        "name": name,
        "weight": 100,
        "codifiedIngredient": (
            {"id": taxonomy_id, "label": name, "isInTaxonomy": True} if taxonomy_id else None
        ),
        "labels": [{"id": lid, "label": lid, "isInTaxonomy": True} for lid in (labels or [])],
        "isInSeason": False,
        "isFreshPlant": False,
        "origin": ({"id": origin, "label": origin, "isInTaxonomy": True} if origin else None),
    }


def build_origin_obj(origin_id: str, label: str | None = None) -> types.TaxonomyItem:
    """Build a ``TaxonomyItem`` representing an ingredient origin."""
    return types.TaxonomyItem(id=origin_id, label=label or origin_id, is_in_taxonomy=True)


def build_codified_ingredient(
    taxonomy_id: str, label: str | None = None
) -> types.CodifiedIngredient:
    """Build a ``CodifiedIngredient`` (an ingredient's "environment match")."""
    return types.CodifiedIngredient(id=taxonomy_id, label=label or taxonomy_id, is_in_taxonomy=True)


def build_ingredient_obj(
    id_: str,
    name: str,
    taxonomy_id: str | None = None,
    weight: float = 100.0,
    labels: list[str] | None = None,
    origin: str | None = None,
    is_fresh_plant: bool = False,
    is_in_season: bool = False,
) -> types.RecipeIngredientInput:
    """Build a ``RecipeIngredientInput`` with a codified ingredient.

    When ``taxonomy_id`` is ``None``, the ingredient has no match
    (``codified_ingredient=None``).

    :param taxonomy_id: taxonomy id of the codified ingredient, or ``None`` when
        the ingredient is not matched
    :param origin: optional origin taxonomy id (e.g. ``"en:france"``)
    :param is_fresh_plant: whether the ingredient is a fresh fruit/vegetable
    :param is_in_season: whether the ingredient is in season (only meaningful
        when ``is_fresh_plant`` is true)
    """
    return types.RecipeIngredientInput(
        id=id_,
        name=name,
        weight=weight,
        codified_ingredient=(
            build_codified_ingredient(taxonomy_id, name) if taxonomy_id is not None else None
        ),
        labels=[build_label_obj(lid) for lid in (labels or [])],
        is_fresh_plant=is_fresh_plant,
        is_in_season=is_in_season,
        origin=build_origin_obj(origin) if origin else None,
    )


def note_ids(notes) -> list[str]:
    """Return the message ids of a list of notes.

    Tests assert on ids rather than on translated text, so they stay independent from the wording and from the request language.
    """
    return [note.id for note in (notes or [])]
