"""HTTP API for recipes scoring.


Note: the business logic is in api/recipes.py,
this file should only handle the HTTP specific parts.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

import api.api_i18n as api_i18n
import api.exceptions as exceptions
import api.fr_impact_score as fr_impact_score
import api.i18n as i18n
import api.logging_config as logging_config
import api.recipes as recipes
import api.score as score
import api.types as types
import api.units as units
from api.query_params import normalize_camel_case_query_params, document_camel_case_parameters
from api.settings import get_settings
from api.warmup import warmup as warmup_caches

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup:
    * configure logs
    * warmup cache if settings.warmup is a non-empty list of language codes
    """
    logging_config.setup_logging()
    settings = get_settings()
    task = None
    if settings.warmup:
        logger.info("Scheduling cache warmup for languages: %s", settings.warmup)
        task = asyncio.create_task(warmup_caches(list(settings.warmup)))
        app.state.warmup_task = task
    try:
        yield
    finally:
        # Cancel an unfinished warmup on shutdown to avoid leaking the task.
        if task is not None and not task.done():
            task.cancel()


app = FastAPI(
    title="Score My Recipe",
    description="A tool to compute Green-Score of recipes.",
    version="0.1.0",
    lifespan=lifespan,
    # Accept camelCase (frontend) query parameters along the snake_case ones,
    # see normalize_camel_case_query_params below.
    dependencies=[Depends(normalize_camel_case_query_params)],
)


def custom_openapi():
    if app.openapi_schema is not None:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        openapi_version=app.openapi_version,
    )
    for path_item in schema["paths"].values():
        for operation in path_item.values():
            if isinstance(operation, dict):
                document_camel_case_parameters(operation)
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi  # ty: ignore[invalid-assignment]


@app.exception_handler(exceptions.AsyncRequestValidationError)
async def async_validation_exception_handler(
    request: Request, exc: exceptions.AsyncRequestValidationError
) -> JSONResponse:
    """Convert async model validation errors into HTTP 422 responses.

    Async validators (e.g. the language/country code checks, run by
    :func:`api.types.async_validate_model`) raise ``pydantic.ValidationError``
    from within the endpoint. FastAPI only auto-converts its own
    ``RequestValidationError`` (raised while parsing the request) to 422, so
    without this handler the async ones would surface as a 500.
    """
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(exc.errors())})


# Allow anyone to call the API from their own apps
app.add_middleware(
    CORSMiddleware,
    # FastAPI doc related to allow_origin (to avoid CORS issues):
    # "It's also possible to declare the list as "*" (a "wildcard") to say that all are allowed.
    # But that will only allow certain types of communication, excluding everything that involves
    # credentials: Cookies, Authorization headers like those used with Bearer Tokens, etc.
    # So, for everything to work correctly, it's better to specify explicitly the allowed origins."
    # => Workaround: use allow_origin_regex
    # Source: https://github.com/tiangolo/fastapi/issues/133#issuecomment-646985050
    allow_origin_regex="https?://.*",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)


@app.get("/")
async def root() -> dict:
    return {"message": "Score My Recipe API"}


@app.get("/v1/health", tags=["monitoring"])
async def health() -> dict:
    return {"status": "ok"}


@app.post("/v1/parse_text", tags=["parse"])
@types.async_validate_model
async def parse_text(request: types.RecipeParseRequest) -> types.RecipeParseResponse:
    """Parse a text and return a list of ingredients with quantities and eventual modifiers"""
    ingredients = await recipes.parse_text(request.text, request.lang)
    await api_i18n.translate_ingredients(ingredients, request.lang)
    return types.RecipeParseResponse(ingredients=ingredients)


@app.post("/v1/parse_csv", tags=["parse"])
@types.async_validate_model
async def parse_csv(request: types.RecipeParseCsvRequest) -> types.RecipeParseCsvResponse:
    """Parse a recipe pasted from a spreadsheet.

    The separator, header row and column roles are auto-detected. The response
    has the same ingredient shape as ``/v1/parse_text`` plus a detection report.
    """
    try:
        response = await recipes.parse_csv(request.text, request.lang)
    except exceptions.CsvParseError as exc:
        _, message = i18n.translate(exc.message_id, exc.params, request.lang)
        raise HTTPException(status_code=422, detail=message)
    await api_i18n.translate_ingredients(response.ingredients, request.lang)
    await api_i18n.translate_notes(response.detection.warnings, request.lang)
    return response


@app.post("/v1/parse_ean_csv", tags=["parse"])
@types.async_validate_model
async def parse_ean_csv(
    request: types.RecipeParseEanCsvRequest,
) -> types.RecipeParseEanCsvResponse:
    """Import ingredients from product EAN codes."""
    try:
        response = await recipes.parse_ean_csv(request.text, request.lang)
    except exceptions.CsvParseError as exc:
        _, message = i18n.translate(exc.message_id, exc.params, request.lang)
        raise HTTPException(status_code=422, detail=message)
    await api_i18n.translate_ingredients(response.ingredients, request.lang)
    return response


@app.get("/v1/origins", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def get_origins(
    filter_query: Annotated[types.OriginsRequest, Query()], response: Response
) -> types.OriginsResponse:
    """Get the list of origins available in the database

    Note: as the list is not too big, we let clients handle suggestions to users
    """
    origins = await recipes.get_origins(filter_query.lang, filter_query.include_synonyms)
    response.headers["Cache-Control"] = "max-age=86400"
    return types.OriginsResponse(origins=origins)


@app.get("/v1/labels", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def get_labels(
    filter_query: Annotated[types.LabelsRequest, Query()], response: Response
) -> types.LabelsResponse:
    """Get the list of labels relevant for green-score computation"""
    labels = await recipes.get_labels(filter_query.lang, filter_query.include_synonyms)
    response.headers["Cache-Control"] = "max-age=86400"
    return types.LabelsResponse(labels=labels)


@app.get("/v1/countries", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def get_countries(
    filter_query: Annotated[types.CountriesRequest, Query()], response: Response
) -> types.CountriesResponse:
    """Get the list of countries relevant for green-score computation"""
    countries = await recipes.get_countries(filter_query.lang, filter_query.include_synonyms)
    response.headers["Cache-Control"] = "max-age=86400"
    return types.CountriesResponse(countries=countries)


@app.get("/v1/ingredients", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def get_ingredients(
    filter_query: Annotated[types.IngredientsRequest, Query()], response: Response
) -> types.IngredientsResponse:
    """Get the list of ingredients relevant for green-score computation"""
    ingredients = await recipes.get_ingredients(filter_query.lang, filter_query.include_synonyms)
    response.headers["Cache-Control"] = "max-age=86400"
    return types.IngredientsResponse(ingredients=ingredients)


@app.get("/v1/units", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def get_units(
    filter_query: Annotated[types.UnitsRequest, Query()], response: Response
) -> types.UnitsResponse:
    """Get the list of units available in the Open Food Facts units taxonomy

    Note: as the list is not too big, we let clients handle suggestions to users.

    When ``ingredient_id`` is provided, the returned units are narrowed to
    those relevant for that ingredient (``g`` always, ``ml`` if the ingredient
    has a density, ``item`` if it has an average weight per unit).
    """
    try:
        unit_list = await units.get_units(
            filter_query.lang,
            filter_query.include_synonyms,
            filter_query.ingredient_id,
        )
    except exceptions.UnknownUnitError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except exceptions.UnknownIngredientError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    response.headers["Cache-Control"] = "max-age=86400"
    return types.UnitsResponse(units=unit_list)


@app.get("/v1/suggest-scored-ingredient", response_model_exclude_none=True, tags=["suggest"])
@types.async_validate_model
async def suggest_scored_ingredient(
    filter_query: Annotated[types.SuggestScoredIngredientRequest, Query()], response: Response
) -> types.SuggestScoredIngredientResponse:
    """Suggest scored ingredient alternatives for an ingredient with no Agribalyse match.

    Given a taxonomy id (typically one returned in ``missing_ingredient_ids``),
    walk down the ingredients taxonomy and return the descendants that resolve
    to an Agribalyse row, so the user can pick a more specific alternative.
    """
    ingredients = await recipes.suggest_scored_ingredient(
        filter_query.lang, filter_query.include_synonyms, filter_query.taxonomy_id
    )
    response.headers["Cache-Control"] = "max-age=86400"
    return types.SuggestScoredIngredientResponse(ingredients=ingredients)


@app.post("/v1/green-score", tags=["compute"])
@types.async_validate_model
async def green_score(request: types.GreenScoreRequest) -> types.GreenScoreResponse:
    """Compute the green-score of a recipe given as a list of ingredients.

    The notes are translated in the request ``lang`` (default ``en``).
    """
    result = await score.compute_green_score(
        request.ingredients,
        accounted_weights=request.accounted_weights,
        country=request.country,
    )
    response = types.GreenScoreResponse(
        global_ef_score=result.global_ef_score,
        normalized_ef_score=result.normalized_ef_score,
        labels_bonus=result.labels_bonus,
        epi_modifier=result.epi_modifier,
        distances_modifier=result.distances_modifier,
        seasonality_modifier=result.seasonality_modifier,
        numeric_score=result.numeric_score,
        letter_grade=result.letter_grade,
        missing_ingredient_ids=result.missing_ingredient_ids,
        notes=result.notes,
        ingredients_notes=result.ingredients_notes,
        ingredients=result.camel_ingredients,
    )
    return await api_i18n.translate_green_score(response, request.lang)


@app.post(
    "/v1/fr-impact-score",
    tags=["compute", "beta"],
    responses={
        # we hade specific 422 and 502 responses
        422: {
            "model": types.HTTPValidationError | types.StrDetailError,
            "description": "Validation Error",
        },
        502: {"model": types.StrDetailError, "description": "Open Food Facts failure"},
    },
)
@types.async_validate_model
async def fr_impact_score_endpoint(
    request: types.FrImpactScoreRequest,
) -> types.FrImpactScoreResponse:
    """Compute the french environmental impact score of a recipe.

    Same request as ``/v1/green-score`` without ``accounted_weights``.
    Only France is supported for now: any other (or missing) country is
    rejected with a 422. OFF failures are surfaced as a 502.

    This is a beta endpoint, result is not yet guaranteed to be accurate,
    and the API may change in the future.
    """
    try:
        return await fr_impact_score.compute_fr_impact_score(request)
    except exceptions.FrImpactClientError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except exceptions.FrImpactOFFError as exc:
        raise HTTPException(status_code=502, detail=exc.message)


@app.get("/v1/convert-quantity", response_model_exclude_none=True, tags=["compute"])
async def convert_quantity(
    filter_query: Annotated[types.ConvertQuantityRequest, Query()], response: Response
) -> types.ConvertQuantityResponse:
    """Convert a quantity given as ``(value, unit)`` to grams.

    For some conversions, ingredient is needed.

    Getting the quantities in grams is needed for green-score computation,
    and possibly other scores.
    """
    try:
        quantity_g = await units.convert_to_g(
            filter_query.value,
            filter_query.unit,
            filter_query.ingredient_id,
        )
    except exceptions.UnknownUnitError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except exceptions.UnknownIngredientError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except exceptions.UnitConversionNotSupportedError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    response.headers["Cache-Control"] = "max-age=86400"
    return types.ConvertQuantityResponse(quantity_g=quantity_g)
