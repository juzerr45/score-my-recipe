import functools
from enum import StrEnum
from typing import Annotated, Any, Optional

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic import SerializationInfo
from pydantic.alias_generators import to_camel
from pydantic_core import ValidationError
from pydantic_async_validation import AsyncValidationModelMixin, async_field_validator

import api.exceptions as api_exceptions
import api.score_types as score_types


# Sentinel value used as a "unit" when the quantity refers to countable items
# (e.g. "1 egg", "2 broccoli") rather than a measurable mass or volume.
# It is deliberately distinct from any OFF taxonomy id (``en:...`` / ``xx:...``)
# so it cannot be confused with a real unit.
ITEM_UNIT = "item"


class CamelModel(BaseModel):
    """Base model for the whole API.

    Exposes camelCase aliases (matching the frontend) in the OpenAPI schema
    and in the serialized JSON, while still accepting snake_case (the Python
    field names) in the input thanks to ``populate_by_name=True``.

    Every API model inherits from this class, so the wire format is camelCase
    everywhere, with snake_case kept as an accepted input for compatibility.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Note(CamelModel):
    """A note about the computation of a score or of a parsed ingredient.

    The computation only fills ``id`` and ``params``;
    the translation fields (``icu_template`` and ``message``) are filled at the API boundary
    (see :func:`api.api_i18n.translate_notes`),
    so that the computation code never depends on a language.
    API consumers get both the raw material (``id``, ``params``, ``icu_template``) and a ready-to-display ``message``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "notes.epi.not_found",
                    "icuTemplate": "EPI modifier: EPI score for origin {origin} not found, "
                    "defaulting to world",
                    "params": {"origin": "France", "origin_id": "en:france"},
                    "message": "EPI modifier: EPI score for origin France not found, "
                    "defaulting to world",
                }
            ]
        }
    )

    id: Annotated[
        str,
        Field(description="Message id, a key in the server translation files"),
    ]
    icu_template: Annotated[
        Optional[str],
        Field(description="Translated ICU message template, with its {placeholders}"),
    ] = None
    params: Annotated[
        dict[str, Any],
        Field(description="Parameters used to render the template"),
    ] = {}
    message: Annotated[
        Optional[str],
        Field(description="The message, already translated and formatted (convenience field)"),
    ] = None

    @model_serializer(mode="wrap")
    def _serialize_with_camel_case_keys(self, handler, info: SerializationInfo):
        """Serialize with camelCase keys whatever the serialization context.

        Pydantic only applies the alias generator when ``by_alias=True`` is set
        on the serialization call. FastAPI does that for typed response models,
        but a ``Note`` embedded in a ``dict[str, Any]`` (eg. the ``params`` of
        another note) is reached through the plain ``Any`` serializer, which
        never sets ``by_alias``. Re-serializing in that case keeps the camelCase
        contract (``icuTemplate``) for every note, wherever it is embedded.

        ``info.by_alias`` being ``None`` is the "schema generation" mode, in
        which Pydantic already picks the aliases on its own.
        """
        if info.by_alias is False:
            return self.model_dump(by_alias=True)
        return handler(self)


def async_validate_model(fn):
    """Decorator to run async validation on a Pydantic model before calling the function.

    The decorated function must have the Pydantic model as first argument
    and will be validated before
    the function is called. If validation fails, a ``ValidationError`` is raised.
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        for arg in list(args) + list(kwargs.values()):
            if isinstance(arg, AsyncValidationModelMixin):
                try:
                    await arg.model_async_validate()
                except ValidationError as e:
                    # encapsulate so that we can use a specific exception handler
                    raise api_exceptions.AsyncRequestValidationError(e.errors()) from e
        return await fn(*args, **kwargs)

    return wrapper


class SuggestedTaxonomyItem(CamelModel):
    """A taxonomy reference with an id and a localized label,
    returned by a suggestion API (eg list of origins, etc.)
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "en:apple", "label": "Apple", "synonyms": ["apples", "pommes"]}]
        }
    )

    id: Annotated[str, Field(description="Taxonomy id of the item")]
    label: Annotated[str, Field(description="Name of the item")]
    synonyms: Annotated[
        Optional[list[str]],
        Field(
            default=None,
            description="Synonyms in the requested language. "
            "Only present in the response when include_synonyms is true.",
        ),
    ]


class TaxonomyItem(CamelModel):
    """A taxonomy reference with an id and a localized label.

    Mirrors the frontend `TaxonomyItem`
    (used for codified ingredients, labels and origins).
    """

    # json_schema_extra is merged with the inherited CamelModel config
    # (alias_generator + populate_by_name are preserved).
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"id": "en:apple", "label": "Apple", "isInTaxonomy": True}]}
    )

    id: Annotated[
        Optional[str],
        Field(
            description="Taxonomy identifier, null when the value is a free-text entry "
            "not resolved to a taxonomy node",
        ),
    ]
    label: Annotated[str, Field(description="Display label in the current language")]
    is_in_taxonomy: Annotated[
        bool, Field(description="Whether the item comes from the taxonomy (true) or is custom")
    ]

    @model_validator(mode="after")
    def _enforce_free_text_not_in_taxonomy(self) -> "TaxonomyItem":
        """A free-text entry (id is None) is, by definition, not resolved to a
        taxonomy node, so it must not be flagged ``is_in_taxonomy=True``.

        This keeps the two fields consistent: an item without a taxonomy id is
        always a custom user entry, never a taxonomy match.
        """
        if self.id is None and self.is_in_taxonomy:
            raise ValueError(
                "is_in_taxonomy must be false when id is null "
                "(a free-text entry is not resolved to a taxonomy node)"
            )
        return self


class CodifiedIngredient(TaxonomyItem):
    """An ingredient matched to a taxonomy node ("environment match").

    Unlike the generic :class:`TaxonomyItem` (which may describe a free-text
    label or origin), a codified ingredient always designates a real taxonomy
    node: "no match" is expressed by the enclosing field being ``None``,
    never by a free-text item.
    """

    id: Annotated[str, Field(description="Taxonomy id of the matched ingredient")]

    @model_validator(mode="after")
    def _enforce_in_taxonomy(self) -> "CodifiedIngredient":
        """A matched ingredient must be flagged as coming from the taxonomy."""
        if not self.is_in_taxonomy:
            raise ValueError("is_in_taxonomy must be true for a codified ingredient")
        return self


class OFFIngredient(CamelModel):
    """Ingredient model for Open Food Facts API"""

    # TODO convert str to bool and is_in_taxonomy to bool
    id: str
    text: str
    quantity: Optional[str] = None
    quantity_ml: Optional[float] = None
    quantity_g: Optional[float] = None
    ecobalyse_code: Optional[str] = None
    ciqual_food_code: Optional[str] = None
    is_in_taxonomy: Optional[int] = None
    origins: Optional[str] = None
    labels: Optional[str] = None

    @field_validator("quantity", mode="before")
    def transform_id_to_str(cls, value) -> str:
        """ensure that the quantity is always a string,
        even if it is a number in the input"""
        return str(value)


class UnitItem(TaxonomyItem):
    """A quantity unit: a TaxonomyItem with an optional short symbol.

    The symbol (e.g. "g", "ml") is used for compact display.
    It is only set when the taxonomy gives a real symbol for the unit.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "xx:kg", "label": "kilogram", "isInTaxonomy": True, "symbol": "kg"}]
        }
    )

    symbol: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Short symbol of the unit (e.g. 'g', 'ml'), "
            "null when the taxonomy has no real symbol for it.",
        ),
    ] = None


class RecipeIngredient(CamelModel):
    """Ingredient model for Score My Recipe API.

    It keeps the user's own wording (``name``, free text)
    separate from the taxonomy ingredient scoring is based on
    (``codified_ingredient``, the "environment match").
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "apple",
                    "codifiedIngredient": {
                        "id": "en:apple",
                        "label": "Apple",
                        "isInTaxonomy": True,
                    },
                    "quantityG": 150.0,
                    "origins": {"id": "en:france", "label": "France", "isInTaxonomy": True},
                    "labels": [{"id": "en:organic", "label": "Organic", "isInTaxonomy": True}],
                    "quantityValue": 0.15,
                    "quantityUnit": {"id": "xx:kg", "label": "kilogram", "isInTaxonomy": True},
                }
            ]
        }
    )

    name: Annotated[
        str,
        Field(description="Ingredient name as written in the recipe (free text)"),
    ]
    codified_ingredient: Annotated[
        Optional[CodifiedIngredient],
        Field(description="Matched taxonomy ingredient, null when nothing matched"),
    ] = None
    quantity_g: Annotated[Optional[float], Field(description="Quantity in grams")] = None
    origins: Annotated[Optional[TaxonomyItem], Field(description="Origins of the ingredient")] = (
        None
    )
    labels: Annotated[
        Optional[list[TaxonomyItem]], Field(description="Labels of the ingredient")
    ] = None
    quantity_value: Annotated[
        Optional[float], Field(description="Numeric value of the quantity")
    ] = None
    quantity_unit: Annotated[
        Optional[UnitItem],
        Field(
            description="Unit of the quantity, as a UnitItem. "
            "Resolved from the parsed unit string through the units taxonomy "
            f"(a free-text entry when unresolvable, or the '{ITEM_UNIT}' "
            "sentinel for countable ingredients with no unit)."
        ),
    ] = None
    notes: Annotated[
        Optional[list[Note]],
        Field(
            description="Notes about the ingredient produced while parsing it. "
            "Known ``id`` values:\n\n"
            "- ``notes.dropped_origins``: the parsed ingredient had several origins, "
            "which are not supported, so they were dropped. "
            "``params``: ``origins`` (string), the raw origin string from the parser."
        ),
    ] = None
    is_in_season: Annotated[
        Optional[bool], Field(description="Whether the ingredient is in season")
    ] = None
    is_fresh_plant: Annotated[
        Optional[bool], Field(description="Whether the ingredient is a fresh plant")
    ] = None


class Origin(SuggestedTaxonomyItem):
    """Origin model for Score My Recipe API"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "en:france", "label": "France", "synonyms": ["french"]}]
        }
    )


class RecipeParseResponse(CamelModel):
    """Response model for parse_text endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ingredients": [
                        {
                            "name": "apple",
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "quantityG": 150.0,
                        },
                        {
                            "name": "wheat flour",
                            "codifiedIngredient": {
                                "id": "en:wheat-flour",
                                "label": "Wheat flour",
                                "isInTaxonomy": True,
                            },
                            "quantityG": 200.0,
                        },
                    ]
                }
            ]
        }
    )

    ingredients: list[RecipeIngredient]


class LangRequest(AsyncValidationModelMixin, BaseModel):
    """Request model for parse_text endpoint.

    It stays a plain ``BaseModel`` (no camelCase alias generator) on purpose:
    FastAPI uses a field alias both for JSON bodies and for query parameters,
    and keeping the multi-word query params (``include_synonyms``,
    ``ingredient_id``, ``taxonomy_id``) in snake_case is the documented and
    backward-compatible behaviour. The single-word fields we use here
    (``lang``, ``text``, ...) have identical snake_case and camelCase names.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{"lang": "en"}]})

    lang: Annotated[str, Field(description="Language for the request (2 or 5 letter code)")]

    @async_field_validator("lang")
    async def check_language_code(self, value: str) -> str:
        """Check if the language code is valid (exists in the OFF languages taxonomy)"""
        import api.checks as checks

        if not await checks.check_language_code(value):
            raise ValueError(f"Language code {value} is not supported")
        return value


class TaxonomyRequest(LangRequest):
    """Base request model for taxonomy endpoints (origins, labels, ingredients).

    Adds the option to request synonyms alongside the canonical label.
    """

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lang": "en", "include_synonyms": False}]}
    )

    include_synonyms: Annotated[
        bool,
        Field(
            default=False,
            description="If true, include the synonyms of each item in the response.",
        ),
    ]


class OriginsRequest(TaxonomyRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lang": "en", "include_synonyms": True}]}
    )
    pass  # No additional fields for now, but we keep the class for future extensions


class RecipeParseRequest(LangRequest):
    """Request model for parse_text endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"lang": "en", "text": "200g of apple, 1 cup of wheat flour"}]
        }
    )

    text: str


class CsvColumnRole(StrEnum):
    """Role inferred for a pasted spreadsheet column."""

    INGREDIENT = "ingredient"
    QUANTITY = "quantity"
    UNIT = "unit"
    ORIGIN = "origin"
    LABELS = "labels"


class CsvColumn(CamelModel):
    """One column detected in pasted spreadsheet data."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"index": 0, "header": "Ingredient", "role": "ingredient", "confidence": 0.9},
                {"index": 1, "header": "Qty", "role": "quantity", "confidence": 1.0},
                {"index": 2, "header": None, "role": None, "confidence": None},
            ]
        }
    )

    index: Annotated[int, Field(description="Zero-based column index")]
    header: Annotated[
        Optional[str],
        Field(description="Header cell value, null when the table has no header"),
    ] = None
    role: Annotated[
        Optional[CsvColumnRole],
        Field(description="Detected role, null when the column was left unassigned"),
    ] = None
    confidence: Annotated[
        Optional[float],
        Field(
            ge=0,
            le=1,
            description="Fraction of sampled values matching the detected role",
        ),
    ] = None


class CsvDetection(CamelModel):
    """Detection report returned alongside parsed CSV ingredients."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "separator": "\t",
                    "hasHeader": True,
                    "rowCount": 12,
                    "sampleSize": 10,
                    "columns": [
                        {
                            "index": 0,
                            "header": "Ingredient",
                            "role": "ingredient",
                            "confidence": 0.9,
                        }
                    ],
                    "warnings": [],
                }
            ]
        }
    )

    separator: Annotated[str, Field(description="Detected column separator character")]
    has_header: Annotated[
        bool, Field(description="Whether the first non-empty row was treated as a header")
    ]
    row_count: Annotated[int, Field(description="Number of non-empty data rows")]
    sample_size: Annotated[
        int, Field(description="Number of valid data rows used to detect column roles")
    ]
    columns: Annotated[list[CsvColumn], Field(description="Detected columns, in order")]
    warnings: Annotated[
        list[Note],
        Field(
            description="Non-fatal detection warnings, translated in the request language. "
            "Known ``id`` values, with their ``params``:\n\n"
            "- ``csv.warnings.rows_without_number``: rows skipped because they had no numeric quantity "
            "(``rows``: comma-separated row numbers).\n"
            "- ``csv.warnings.rows_missing_quantity``: rows skipped because the quantity column was empty, "
            "un-parsable or invalid (eg. negative) (``rows``).\n"
            "- ``csv.warnings.rows_missing_ingredient``: rows skipped because they had no ingredient name "
            "(``rows``).\n"
            "- ``csv.warnings.ragged_rows``: rows with a different number of columns (``rows``).\n"
            "- ``csv.warnings.ambiguous_columns``: columns matching several roles equally and left unassigned "
            "(``columns``: comma-separated column references).\n"
            "- ``csv.warnings.duplicate_ingredient_columns``: extra ingredient columns ignored (``columns``).\n"
            "- ``csv.warnings.duplicate_quantity_columns``: extra quantity columns ignored (``columns``).\n"
            "- ``csv.warnings.duplicate_unit_columns``: extra unit columns ignored (``columns``).\n"
            "- ``csv.warnings.duplicate_origin_columns``: extra origin columns ignored (``columns``).\n"
            "- ``csv.warnings.ingredient_fallback_taxonomy``: no clear ingredient column, "
            "one chosen from taxonomy matches (``column``: 1-based column index or column header).\n"
            "- ``csv.warnings.ingredient_fallback_shape``: no ingredient name matched the taxonomy, "
            "one column chosen from its text shape (``column``: 1-based column index or column header).\n"
            "- ``csv.warnings.multiple_origins``: several origins found, only the first kept (``rows``).\n"
            "- ``csv.warnings.extra_ingredients``: the parser returned more ingredients than data rows, "
            "the extra ones were ignored (``count``: number of extra results).\n"
            "- ``csv.warnings.missing_ingredients``: the parser returned no result for some rows "
            "(``count``: number of missing rows, ``rows``)."
        ),
    ] = []


class RecipeParseCsvResponse(RecipeParseResponse):
    """Response model for the parse_csv endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ingredients": [
                        {
                            "name": "apple",
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "quantityG": 150.0,
                        }
                    ],
                    "detection": {
                        "separator": "\t",
                        "hasHeader": True,
                        "rowCount": 1,
                        "sampleSize": 1,
                        "columns": [
                            {
                                "index": 0,
                                "header": "Ingredient",
                                "role": "ingredient",
                                "confidence": 1.0,
                            }
                        ],
                        "warnings": [],
                    },
                }
            ]
        }
    )

    detection: Annotated[CsvDetection, Field(description="CSV detection report")]


class RecipeParseCsvRequest(LangRequest):
    """Request model for parse_csv endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "lang": "en",
                    "text": "Ingredient\tQuantity\tUnit\napple\t150\tg\nflour\t200\tg",
                }
            ]
        }
    )

    text: Annotated[str, Field(description="Pasted spreadsheet data")]


class OriginsResponse(CamelModel):
    """Response model for get_origins endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "origins": [
                        {"id": "en:france", "label": "France", "synonyms": ["french"]},
                        {"id": "en:spain", "label": "Spain", "synonyms": ["spanish"]},
                    ]
                }
            ]
        }
    )

    origins: list[Origin]


class Label(SuggestedTaxonomyItem):
    """Label model for Score My Recipe API"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "en:eu-organic", "label": "EU Organic", "synonyms": ["bio"]}]
        }
    )


class LabelsRequest(TaxonomyRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lang": "en", "include_synonyms": False}]}
    )
    pass


class LabelsResponse(CamelModel):
    """Response model for get_labels endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "labels": [
                        {"id": "en:eu-organic", "label": "EU Organic"},
                        {"id": "en:fair-trade", "label": "Fair Trade"},
                    ]
                }
            ]
        }
    )

    labels: list[Label]


class Country(SuggestedTaxonomyItem):
    """Country model for Score My Recipe API"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "en:france", "label": "France", "synonyms": ["french"]}]
        }
    )

    country_code: Annotated[
        Optional[str],
        Field(
            default=None,
            description="ISO 3166-1 alpha-2 country code",
        ),
    ]


class CountriesRequest(TaxonomyRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lang": "en", "include_synonyms": False}]}
    )
    pass


class CountriesResponse(CamelModel):
    """Response model for get_countries endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "countries": [
                        {"id": "en:france", "label": "France"},
                        {"id": "en:spain", "label": "Spain"},
                    ]
                }
            ]
        }
    )

    countries: list[Country]


class Ingredient(SuggestedTaxonomyItem):
    """Ingredient model for Score My Recipe API"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"id": "en:apple", "label": "Apple", "synonyms": ["apples"]}]
        }
    )


class SuggestedIngredient(Ingredient):
    """An ingredient returned by the autocomplete API (``get_ingredients``),
    annotated with whether it can be scored in the green-score computation.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"id": "en:apple", "label": "Apple", "hasEfScore": True},
                {"id": "en:water", "label": "Water", "hasEfScore": False},
            ]
        }
    )

    has_ef_score: Annotated[
        bool,
        Field(
            description="Whether the ingredient resolves to an Agribalyse row "
            "with an EF score, i.e. whether it can be scored in the "
            "green-score computation."
        ),
    ]
    is_fresh_plant: bool | None = None
    is_in_season: bool | None = None


class IngredientsRequest(TaxonomyRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lang": "en", "include_synonyms": True}]}
    )
    pass


class IngredientsResponse(CamelModel):
    """Response model for get_ingredients endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ingredients": [
                        {"id": "en:apple", "label": "Apple", "hasEfScore": True},
                        {"id": "en:wheat-flour", "label": "Wheat flour", "hasEfScore": False},
                    ]
                }
            ]
        }
    )

    ingredients: list[SuggestedIngredient]


class Unit(SuggestedTaxonomyItem):
    """Unit model for Score My Recipe API"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"id": "en:gram", "label": "gram", "standardUnit": "g", "synonyms": ["g", "grams"]}
            ]
        }
    )

    standard_unit: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Standard unit the unit converts to (e.g. 'g', 'ml', 'kJ'). "
            "Omitted when the taxonomy does not define one for this unit.",
        ),
    ]
    symbol: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Short symbol of the unit (e.g. 'g', 'ml'). "
            "Omitted when the taxonomy has no real symbol for it.",
        ),
    ] = None


class UnitsRequest(TaxonomyRequest):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"lang": "en", "include_synonyms": False},
                {
                    "lang": "en",
                    "include_synonyms": False,
                    "ingredient_id": "en:egg",
                },
            ]
        }
    )

    ingredient_id: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Taxonomy id of an ingredient. When provided, the returned "
            "units are narrowed to those relevant for that ingredient: ``g`` units "
            "are always included, ``ml`` units only if the ingredient defines a "
            "positive ``density_g_per_ml``, and the ``item`` unit only if it defines "
            "a positive ``average_weight_per_unit``.",
        ),
    ] = None


class UnitsResponse(CamelModel):
    """Response model for get_units endpoint"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "units": [
                        {"id": "en:gram", "label": "gram", "standardUnit": "g"},
                        {"id": "en:cup", "label": "cup", "standardUnit": "ml"},
                    ]
                }
            ]
        }
    )

    units: list[Unit]


class ScoredIngredient(Ingredient):
    """An ingredient alternative with its matching Agribalyse row code.

    Mirrors the ``Ingredient`` structure (so it can be presented to the user just
    like the ``get_ingredients`` results) and adds the Agribalyse row code that
    the suggestion resolves to.
    """

    agribalyse_code: Annotated[
        str,
        Field(description="The Agribalyse row code (row identity) matching this ingredient"),
    ]

    # json_schema_extra is merged with the inherited CamelModel config
    # (alias_generator + populate_by_name are preserved).
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"id": "en:apple", "label": "Apple", "agribalyseCode": "10001"},
                {"id": "en:wheat-flour", "label": "Wheat flour", "agribalyseCode": "10602"},
            ]
        },
    )


class SuggestScoredIngredientRequest(TaxonomyRequest):
    """Request model for the suggest-scored-ingredient endpoint."""

    taxonomy_id: Annotated[
        str,
        Field(description="Taxonomy id of the ingredient to find alternatives for"),
    ]

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"lang": "en", "include_synonyms": False, "taxonomy_id": "en:meat"}]
        }
    )


class SuggestScoredIngredientResponse(CamelModel):
    """Response model for the suggest-scored-ingredient endpoint."""

    ingredients: list[ScoredIngredient]


# --- Green-score computation -------------------------------------------------
#
# The following models mirror the frontend ingredient structures
# (see `frontend/src/lib/types/ingredient.ts`), using the common CamelModel
# base so the JSON matches what the SvelteKit frontend sends.


class RecipeIngredientInput(CamelModel):
    """A single ingredient of a recipe"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "i1",
                    "name": "apple",
                    "weight": 150,
                    "codifiedIngredient": {
                        "id": "en:apple",
                        "label": "Apple",
                        "isInTaxonomy": True,
                    },
                    "labels": [
                        {
                            "id": "en:eu-organic",
                            "label": "EU Organic",
                            "isInTaxonomy": True,
                        }
                    ],
                    "isInSeason": False,
                    "origin": {
                        "id": "en:france",
                        "label": "France",
                        "isInTaxonomy": True,
                    },
                }
            ]
        }
    )

    # TODO: decide if we keep id and name
    id: Annotated[str, Field(description="Unique identifier for the ingredient")]
    name: Annotated[str, Field(description="Ingredient name as written in the recipe (free text)")]
    weight: Annotated[float, Field(description="Weight in grams")]
    codified_ingredient: Annotated[
        Optional[CodifiedIngredient],
        Field(
            description="Matched taxonomy ingredient used for scoring, null when nothing matched"
        ),
    ] = None
    labels: Annotated[
        list[TaxonomyItem], Field(description="Labels / certifications (organic, fair-trade...)")
    ] = []
    is_fresh_plant: Annotated[
        bool, Field(description="Whether the ingredient is a fresh plant")
    ] = False
    is_in_season: Annotated[bool, Field(description="Whether the ingredient is in season")] = False
    origin: Annotated[
        Optional[TaxonomyItem], Field(description="Origin country/region, null if unspecified")
    ] = None


def validate_unique_ingredient_ids(
    ingredients: list[RecipeIngredientInput],
) -> list[RecipeIngredientInput]:
    """Ensure that ingredient ids are unique within a recipe.

    Ingredient ids are the key used to correlate per-ingredient results
    (``missingIngredientIds``, ``ingredientsNotes``...) back to the input rows,
    so a duplicate id would silently conflate two distinct ingredients.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    for ingredient in ingredients:
        if ingredient.id in seen and ingredient.id not in duplicates:
            duplicates.append(ingredient.id)
        seen.add(ingredient.id)
    if duplicates:
        raise ValueError(f"Duplicate ingredient ids: {', '.join(duplicates)}")
    return ingredients


RecipeInput = Annotated[
    list[RecipeIngredientInput],
    AfterValidator(validate_unique_ingredient_ids),
]

class RecipePackagingInput(CamelModel):
    """One packaging component of the final recipe."""

    number_of_units: int = Field(default=1, gt=0)
    shape: Optional[str] = None
    material: Optional[str] = None
    recycling: Optional[str] = None
    quantity_per_unit: Optional[str] = None
    weight_measured: Optional[float] = Field(default=None, gt=0)


class RecipeScoreRequest(CamelModel):
    """Base request body for the recipe score computation endpoints.

    It holds the fields shared by every recipe score (green-score, french
    environmental impact score): the ingredients, and the ``country`` / ``lang``
    context. Score-specific requests inherit from it and add the fields they
    need (e.g. ``accounted_weights`` for the green-score).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "country": "FR",
                    "ingredients": [
                        {
                            "id": "i1",
                            "name": "apple",
                            "weight": 150,
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "labels": [],
                            "isInSeason": False,
                            "origin": None,
                        },
                        {
                            "id": "i2",
                            "name": "wheat flour",
                            "weight": 200,
                            "codifiedIngredient": {
                                "id": "en:wheat-flour",
                                "label": "Wheat flour",
                                "isInTaxonomy": True,
                            },
                            "labels": [],
                            "isInSeason": False,
                            "origin": None,
                        },
                    ],
                }
            ]
        }
    )

    ingredients: Annotated[RecipeInput, Field(description="The ingredients of the recipe")]

    packaging: Annotated[
        list[RecipePackagingInput],
        Field(description="Packaging components of the final recipe"),
    ] = Field(default_factory=list)

    country: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Country code (ISO 3166-1 alpha-2) to compute the distance modifier for the recipe."
            "If not provided, the distance will always be world",
        ),
    ] = None

    lang: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Language code used to translate the notes "
            "(e.g. 'fr'). Defaults to 'en'; unknown languages fall back to en-US.",
        ),
    ] = None

    @field_validator("country", mode="before")
    def upper_country_code(cls, value: Optional[str]) -> Optional[str]:
        """Ensure the country code is uppercase (ISO 3166-1 alpha-2)

        And is a 2-letter code if provided. If not, return None.
        """
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"Country code must be a string, got {type(value)}")
        if len(value) != 2:
            raise ValueError(f"Country code must be 2 letters, got {value}")
        return value.upper()

    @async_field_validator("country")
    async def check_country_code(self, value: str) -> str:
        """Check if the country code is valid (exists in the OFF countries taxonomy)"""
        import api.checks as checks

        if not await checks.check_country_code(value):
            raise ValueError(f"Country code {value} is not supported")
        return value


class GreenScoreRequest(RecipeScoreRequest):
    """Request body for the green-score computation endpoint.

    It is the generic :class:`RecipeScoreRequest` plus the choice of which
    ingredient weights are accounted for in the ratios.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "country": "FR",
                    "accountedWeights": "scorable",
                    "maxUnscoredWeightRatio": 0.1,
                    "ingredients": [
                        {
                            "id": "i1",
                            "name": "apple",
                            "weight": 150,
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "labels": [],
                            "isInSeason": False,
                            "origin": None,
                        }
                    ],
                }
            ]
        }
    )

    accounted_weights: Annotated[
        score_types.AccountedWeights,
        Field(
            default=score_types.AccountedWeights.ONLY_SCORABLE,
            description=score_types.AccountedWeights.__doc__,
        ),
    ] = score_types.AccountedWeights.ONLY_SCORABLE

    max_unscored_weight_ratio: Annotated[
        float,
        Field(
            ge=0,
            le=1,
            description=(
                "Maximum share (0 to 1) of the recipe weight that may be "
                "non-scorable. Above it, the Green-Score is unknown. "
                "1 disables the check."
            ),
        ),
    ] = 0.1


class ValidationErrorItem(CamelModel):
    """One field error, as returned by FastAPI in a validation ``detail`` list.

    FastAPI only defines that shape as a raw dict when generating the schema,
    so we model it to be able to document the validation error response.
    """

    loc: list[str | int]
    msg: str
    type: str
    input: Any = None
    ctx: Optional[dict[str, Any]] = None


class HTTPValidationError(CamelModel):
    """Validation error body, whose ``detail`` is a list of field errors."""

    detail: list[ValidationErrorItem] = []


class StrDetailError(CamelModel):
    """Error body whose ``detail`` is a ready-to-display message.

    Used by the endpoints raising ``HTTPException`` with a plain string detail
    (e.g. ``/v1/fr-impact-score``), as opposed to FastAPI's default validation
    error body whose ``detail`` is a list of field errors.
    """

    detail: Annotated[str, Field(description="The error message, ready to display")]


class FrImpactScoreRequest(RecipeScoreRequest):
    """Request body for the french environmental impact score endpoint.

    Same shape as the :class:`RecipeScoreRequest` (the green-score request
    without ``accounted_weights``). The country restriction (only France is
    supported for now) is a business rule enforced in
    :func:`api.fr_impact_score.compute_fr_impact_score`,
    so the request shape stays the same for every country.

    Setting ``debug`` to true adds a ``debug`` field to the response,
    containing OFF's whole raw response.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "country": "FR",
                    "lang": "en",
                    "ingredients": [
                        {
                            "id": "i1",
                            "name": "apple",
                            "weight": 150,
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "labels": [],
                            "isInSeason": False,
                            "origin": None,
                        }
                    ],
                }
            ]
        }
    )

    debug: Annotated[
        Optional[bool],
        Field(
            default=None,
            description="When true, the response includes a ``debug`` field "
            "with OFF's whole raw response. "
            "Meant for troubleshooting only.",
        ),
    ] = None


class IngredientAgribalyse(CamelModel):
    """Per-ingredient result of the green-score computation.

    Agribalyse row it resolved to,
    so any API client can show which match backed the score.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "i1",
                    "name": "my grandma's apples",
                    "codifiedIngredient": {
                        "id": "en:apple",
                        "label": "Apple",
                        "isInTaxonomy": True,
                    },
                    "matchedCode": "10001",
                    "codeSource": "agribalyse_food_code",
                    "agribalyse": {
                        "code": "10001",
                        "ciqualCode": "20001",
                        "nameFr": "Apple",
                        "score": 0.3,
                    },
                }
            ]
        }
    )

    id: Annotated[str, Field(description="The frontend ingredient id")]
    name: Annotated[str, Field(description="The ingredient name as written in the recipe")]
    codified_ingredient: Annotated[
        Optional[CodifiedIngredient],
        Field(description="The taxonomy ingredient this row was scored against, null if none"),
    ] = None
    matched_code: Annotated[
        Optional[str], Field(description="The code used to find the Agribalyse row, null if none")
    ] = None
    code_source: Annotated[
        Optional[str],
        Field(description="The taxonomy property that yielded the code, null if none"),
    ] = None
    agribalyse: Annotated[
        Optional[dict[str, Any]],
        Field(description="The matching Agribalyse row as a dict, null if not found"),
    ] = None

    @property
    def camelcased_agribalyse(self) -> Optional[dict[str, Any]]:
        """Return the matching Agribalyse row with camelCase keys, or None if not found."""
        if self.agribalyse is None:
            return None
        return {to_camel(k): v for k, v in self.agribalyse.items()}


class GreenScoreResponse(CamelModel):
    """Response model for the green-score computation endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "numericScore": 76.38,
                    "letterGrade": "A",
                    "missingIngredientIds": [],
                    "ingredients": [
                        {
                            "id": "i1",
                            "name": "my grandma's apples",
                            "codifiedIngredient": {
                                "id": "en:apple",
                                "label": "Apple",
                                "isInTaxonomy": True,
                            },
                            "matchedCode": "10001",
                            "codeSource": "agribalyse_food_code",
                        }
                    ],
                }
            ]
        }
    )

    global_ef_score: Annotated[
        Optional[float],
        Field(
            description="The computed global EF score of the recipe, null if no ingredients have a score"
        ),
    ] = None
    normalized_ef_score: Annotated[
        Optional[float],
        Field(
            description="The normalized global EF score of the recipe (0-100 higher is better), "
            "null if no ingredients have a score"
        ),
    ] = None
    labels_bonus: Annotated[
        Optional[float],
        Field(
            description="The bonus from ingredient labels, null if no ingredients have a score, 0 if no labels"
        ),
    ] = None
    epi_modifier: Annotated[
        Optional[float],
        Field(
            description="The modifier from ingredient origin agricultural system (EPI), null if no ingredients have a score"
        ),
    ] = None
    distances_modifier: Annotated[
        Optional[float],
        Field(
            description="The modifier from ingredient origin distance, null if no ingredients have a score"
        ),
    ] = None
    seasonality_modifier: Annotated[
        Optional[float],
        Field(
            description="The modifier from ingredient seasonality, null if no ingredients have a score"
        ),

    ] = None
    packaging_modifier: Annotated[
        Optional[float],
        Field(
            description="The packaging penalty applied to the Green Score"
        ),
    ] = None
    numeric_score: Annotated[
        Optional[float],
        Field(
            description="The computed green-score of the recipe, null if no ingredients have a score"
        ),
    ] = None
    letter_grade: Annotated[
        Optional[str],
        Field(
            description="The letter grade corresponding to the numeric score, null if no ingredients have a score"
        ),
    ] = None
    missing_ingredient_ids: Annotated[
        list[str],
        Field(
            description="List of ingredient ids that were missing from the Agribalyse computation"
        ),
    ] = []
    notes: Annotated[
        Optional[list[Note]],
        Field(
            description="Notes about the recipe-level score computation, "
            "null when there is no score (except the unscored-weight note below). "
            "Known ``id`` values:\n\n"
            "- ``notes.seasonality.no_fresh_produce``: the recipe has no fresh produce, "
            "so there is no seasonality bonus/malus (no ``params``).\n"
            "- ``notes.seasonality.all_in_season``: all fresh produce is in season, "
            "maximum seasonality bonus (no ``params``).\n"
            "- ``notes.unscored_weight_above_threshold``: too much of the recipe weight "
            "could not be scored, so the Green-Score is unknown "
            "(``percent``: unscored share of the weight)."
        ),
    ] = None
    ingredients_notes: Annotated[
        Optional[dict[str, list[Note]]],
        Field(
            description="Per-ingredient notes keyed by ingredient id, "
            "only entries with at least one note are included, "
            "null if no ingredients have a score. "
            "Known ``id`` values, with their ``params``:\n\n"
            "- ``notes.label_not_scored``: a label does not contribute to the Green-Score "
            "(``label``: localized label name, ``label_id``: label taxonomy id).\n"
            "- ``notes.label_restricted``: a label bonus does not apply to this ingredient type "
            "(``label``: localized label name, ``label_id``: label taxonomy id, "
            "``ingredient``: localized ingredient name, "
            "``ingredient_id``: codified ingredient taxonomy id).\n"
            "- ``notes.epi.label_bonus``: the EPI modifier is skipped because the ingredient already "
            "has a label bonus (they are not cumulative; no ``params``).\n"
            "- ``notes.epi.no_origin``: no origin, the EPI modifier defaults to world (no ``params``).\n"
            "- ``notes.epi.not_found``: no EPI score for this origin, the modifier defaults to world "
            "(``origin``: localized origin name, ``origin_id``: origin taxonomy id).\n"
            "- ``notes.distance.no_country``: the request had no country, "
            "the distance modifier defaults to world (no ``params``).\n"
            "- ``notes.distance.no_origin``: the ingredient has no origin, "
            "the distance modifier defaults to world (no ``params``).\n"
            "- ``notes.distance.not_found``: no distance score for this origin and country, "
            "the modifier defaults to world (``origin``: localized origin name, "
            "``origin_id``: origin taxonomy id, ``country``: localized country name, "
            "``country_id``: ISO-2 country code)."
        ),
    ] = None
    ingredients: Annotated[
        list[IngredientAgribalyse],
        Field(
            default_factory=list,
            description="Per-ingredient results, "
            "echoing the user's ingredient name, "
            "the taxonomy ingredient scored "
            "and the Agribalyse row it resolved to.",
        ),
    ]

    @property
    def camel_ingredients(self) -> list[IngredientAgribalyse]:
        """Return the ingredients with camelCase keys for the Agribalyse row."""
        return [
            ingredient.model_copy(update={"agribalyse": ingredient.camelcased_agribalyse})
            for ingredient in self.ingredients
        ]


class ConvertQuantityRequest(BaseModel):
    """Query parameters for the ``GET /v1/convert-quantity`` endpoint.

    Kept as a plain ``BaseModel`` so that the query params (``ingredient_id``)
    stay snake_case, consistently with the other GET endpoints.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"value": 2, "unit": "xx:kg"},
                {"value": 3, "unit": "item", "ingredient_id": "en:egg"},
                {"value": 200, "unit": "en:cup", "ingredient_id": "en:milk"},
            ]
        }
    )

    value: Annotated[float, Field(ge=0, description="Numeric value of the quantity")]
    unit: Annotated[
        str,
        Field(
            description=f"Unit taxonomy id (e.g. 'xx:kg') or the '{ITEM_UNIT}' "
            "sentinel for countable ingredients."
        ),
    ]
    ingredient_id: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Taxonomy id of the ingredient.\n\n"
            "Required when the unit is a volume unit "
            "(to look up density_g_per_ml) "
            f"or the '{ITEM_UNIT}' sentinel "
            f"(to look up average_weight_per_unit).\n\n"
            "Optional for mass units.",
        ),
    ] = None


class ConvertQuantityResponse(CamelModel):
    """Response model for the ``GET /v1/convert-quantity`` endpoint."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"quantityG": 2000}]})

    quantity_g: Annotated[float, Field(description="The quantity converted to grams")]


# --- French environmental impact score ----------------------------------------
#
# The score is computed by Open Food Facts (ecobalyse) from the recipe
# ingredients we send to its ``product_services`` endpoint. The models below are
# split in two families:
#
# * ``OFF*`` models mirror the raw OFF JSON (snake_case, tolerant/optional), so
#   we can detect skipped/failed computations before mapping.
# * the ``FrImpact*`` models are our public (camelCase) response.


class OFFEnvironmentalImpactCompositionScore(BaseModel):
    """OFF raw ecobalyse score of one composition entry."""

    ecs: Optional[float] = None
    complements: Optional[float] = None


class OFFEnvironmentalImpactComposition(BaseModel):
    """OFF raw ecobalyse composition entry (one resolved ingredient)."""

    name: Optional[str] = None
    mass: Optional[float] = None
    # OFF returns a per-entry breakdown object here (e.g. ``{}``), unlike the
    # numeric ``score.complements`` below; we do not consume it, so keep it
    # permissive to accept the object form.
    complements: Optional[dict] = None
    score: Optional[OFFEnvironmentalImpactCompositionScore] = None


class OFFEnvironmentalImpactStages(BaseModel):
    """OFF raw ecobalyse impact breakdown by life cycle stage."""

    assembly: Optional[float] = None
    distribution: Optional[float] = None
    end_of_life: Optional[float] = None
    materials: Optional[float] = None
    packaging: Optional[float] = None
    transform: Optional[float] = None
    transports: Optional[float] = None
    usage: Optional[float] = None


class OFFEnvironmentalImpactEcobalyseResponse(BaseModel):
    """OFF raw ``ecobalyse_response`` object.

    Only the fields we consume are modeled; unknown keys are ignored.
    """

    composition: list[OFFEnvironmentalImpactComposition] = []
    product_mass: Optional[float] = None
    score: Optional[OFFEnvironmentalImpactCompositionScore] = None
    stages: Optional[OFFEnvironmentalImpactStages] = None


class OFFEnvironmentalImpact(BaseModel):
    """OFF raw ``product.environmental_impact`` object."""

    ecs_per: Optional[str] = None
    ecs_per_100g_or_100ml: Optional[float] = None
    ecs_per_product: Optional[float] = None
    ecobalyse_response: Optional[OFFEnvironmentalImpactEcobalyseResponse] = None
    # When the computation is skipped, OFF explains why (e.g.
    # "insufficient_ingredients_coverage") instead of returning a response.
    ecobalyse_skipped: Optional[int] = None
    ecobalyse_skip_reason: Optional[str] = None


class OFFEnvironmentalImpactIngredient(BaseModel):
    """OFF raw ingredient of the ``product_services`` response.

    Unknown keys are ignored, so this stays valid whichever ``services`` are
    requested. We only consume the ecobalyse match; the other fields
    (percents, quantity, ciqual codes) are declared for documentation and
    forward compatibility.
    """

    id: str
    text: Optional[str] = None
    is_in_taxonomy: Optional[int] = None
    percent: Optional[float] = None
    percent_estimate: Optional[float] = None
    percent_min: Optional[float] = None
    percent_max: Optional[float] = None
    quantity_g: Optional[float] = None
    ciqual_food_code: Optional[str] = None
    ciqual_proxy_food_code: Optional[str] = None
    ecobalyse_id: Optional[str] = None
    ecobalyse_name: Optional[str] = None
    ecobalyse_proxy_id: Optional[str] = None
    ecobalyse_proxy_name: Optional[str] = None

    @field_validator("is_in_taxonomy", mode="before")
    def transform_bool_to_int(cls, value) -> Optional[int]:
        """Normalize the ``is_in_taxonomy`` flag, returned as int or bool by OFF."""
        if value is None:
            return None
        return 1 if value else 0


class OFFEnvironmentalImpactProduct(BaseModel):
    """OFF raw ``product`` object of the environmental impact response."""

    environmental_impact: Optional[OFFEnvironmentalImpact] = None
    ingredients: list[OFFEnvironmentalImpactIngredient] = []
    misc_tags: list[str] = []


class OFFEnvironmentalImpactResponse(BaseModel):
    """OFF raw response of the ``POST /api/v3/product_services`` call."""

    errors: list = []
    product: OFFEnvironmentalImpactProduct
    # Also returned by the endpoint; kept for forward compatibility (e.g. to
    # surface the ``en:ecobalyse-*`` status later).
    status: Optional[str] = None
    services: list[str] = []
    fields: list[str] = []
    warnings: list = []


class FrImpactEcobalyse(CamelModel):
    """The ecobalyse match of an ingredient, direct or through a proxy."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "f3410a4c-8760-4d79-b1be-7bc961483b6e",
                    "name": "Oeuf, décoquillé, de poule, de cane ou d'oie, cru",
                    "isProxy": False,
                }
            ]
        }
    )

    id: Annotated[str, Field(description="The ecobalyse id the ingredient resolves to")]
    name: Annotated[str, Field(description="The ecobalyse name of that id")]
    is_proxy: Annotated[
        bool,
        Field(
            description="True when the match comes from ``ecobalyse_proxy_id`` "
            "(a proxy food) rather than a direct ``ecobalyse_id``"
        ),
    ]


class FrImpactIngredient(CamelModel):
    """One parsed ingredient of the recipe, as seen by OFF."""

    id: Annotated[str, Field(description="The request line id of the ingredient")]
    name: Annotated[
        str,
        Field(
            description="The ingredient name: its taxonomy label in the request language, "
            "or the recipe's free-text name when it has no match"
        ),
    ]
    taxonomy_id: Annotated[
        Optional[str],
        Field(description="OFF taxonomy id of the ingredient, null when not in taxonomy"),
    ] = None
    ecobalyse: Annotated[
        Optional[FrImpactEcobalyse],
        Field(description="The ecobalyse match, null when OFF found none (not scored)"),
    ] = None


class FrImpactCompositionScore(CamelModel):
    """The ecobalyse score of one composition entry."""

    ecs: Annotated[float, Field(description="The ECS (ecosystem cost) of the entry")]


class FrImpactCompositionItem(CamelModel):
    """One entry of the ecobalyse composition (a resolved ingredient and its cost)."""

    name: Annotated[str, Field(description="Name of the resolved ingredient")]
    mass: Annotated[float, Field(description="Mass of the ingredient in kg")]
    score: Annotated[FrImpactCompositionScore, Field(description="The entry ecobalyse score")]


class FrImpactStages(CamelModel):
    """Impact breakdown by life cycle stage (all optional, OFF may omit some)."""

    assembly: Optional[float] = None
    distribution: Optional[float] = None
    end_of_life: Optional[float] = None
    materials: Optional[float] = None
    packaging: Optional[float] = None
    transform: Optional[float] = None
    transports: Optional[float] = None
    usage: Optional[float] = None


class FrImpactScoreDebug(CamelModel):
    """Debug details of an FR impact score computation (only when requested)."""

    off_response: Annotated[
        dict,
        Field(description="The whole raw JSON response returned by OFF"),
    ]


class FrImpactScoreResponse(CamelModel):
    """Response model for the french environmental impact score endpoint.

    The score is only returned when OFF could compute it: skipped or failed
    computations are surfaced as HTTP errors instead (see ``api.api``).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ecsPerProduct": 2464.03,
                    "ecsPer100gOr100ml": 102.67,
                    "ecsPer": "100g",
                    "stages": {
                        "assembly": 0,
                        "distribution": 3.81,
                        "endOfLife": 0,
                        "materials": 2122.8,
                        "packaging": 0,
                        "transform": 0,
                        "transports": 337.42,
                        "usage": 0,
                    },
                    "composition": [
                        {"name": "œuf", "mass": 1.48, "score": {"ecs": 2062.9}},
                        {"name": "lait", "mass": 0.23, "score": {"ecs": 33.83}},
                    ],
                    "ingredients": [
                        {
                            "id": "i1",
                            "name": "œuf",
                            "taxonomyId": "en:egg",
                            "ecobalyse": {
                                "id": "f3410a4c-8760-4d79-b1be-7bc961483b6e",
                                "name": "Oeuf, décoquillé, cru",
                                "isProxy": False,
                            },
                        }
                    ],
                    "missingIngredientIds": [],
                }
            ]
        }
    )

    ecs_per_product: Annotated[float, Field(description="Total ECS of the recipe")]
    ecs_per_100g_or_100ml: Annotated[
        float,
        Field(
            serialization_alias="ecsPer100gOr100ml",
            validation_alias="ecsPer100gOr100ml",
            description="ECS of the recipe per 100g or 100ml",
        ),
    ]
    ecs_per: Annotated[str, Field(description="Basis of the per-100 score (e.g. '100g')")]
    stages: Annotated[FrImpactStages, Field(description="Impact breakdown by life cycle stage")]
    composition: Annotated[
        list[FrImpactCompositionItem],
        Field(description="The ecobalyse composition entries, as resolved by OFF"),
    ] = []
    ingredients: Annotated[
        list[FrImpactIngredient],
        Field(description="The parsed ingredients, aligned with the request lines"),
    ] = []
    missing_ingredient_ids: Annotated[
        list[str],
        Field(
            description="Request line ids of the ingredients that resolved to neither "
            "an ecobalyse id nor a proxy: they could not be scored"
        ),
    ] = []
    debug: Annotated[
        Optional[FrImpactScoreDebug],
        Field(
            default=None,
            description="Debug details (OFF text and raw OFF response), "
            "only filled when the request asked for it (null otherwise).",
        ),
    ] = None
