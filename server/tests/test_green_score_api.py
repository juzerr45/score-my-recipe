"""Tests for the ``POST /v1/green-score`` HTTP endpoint."""

from fastapi.testclient import TestClient

from api.api import app
from tests.helpers import (
    create_taxonomy,
    create_taxonomy_node,
    build_ingredient_dict,
    patch_epi_modifiers,
    patch_ingredients_taxonomy,
    patch_origins_taxonomy,
)

client = TestClient(app)


def test_api_accepts_camel_case_payload(agribalyse_index):
    """The endpoint accepts the frontend camelCase payload and returns a score."""
    taxonomy = create_taxonomy(
        {
            "en:apple": create_taxonomy_node(
                "en:apple", properties={"agribalyse_food_code": {"en": "10001"}}
            )
        }
    )
    with patch_ingredients_taxonomy(taxonomy):
        response = client.post(
            "/v1/green-score",
            json={"ingredients": [build_ingredient_dict("i1", "apple", "en:apple")]},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["numericScore"] is not None
    assert body["letterGrade"] == "C"
    assert body["missingIngredientIds"] == []


def test_api_empty_recipe():
    """An empty ingredients list returns a null score with no missing ingredients."""
    with patch_ingredients_taxonomy(create_taxonomy({})):
        response = client.post("/v1/green-score", json={"ingredients": []})
    assert response.status_code == 200
    assert response.json() == {
        "globalEfScore": None,
        "normalizedEfScore": None,
        "labelsBonus": None,
        "epiModifier": None,
        "distancesModifier": None,
        "seasonalityModifier": None,
        "packagingModifier": None,
        "numericScore": None,
        "letterGrade": None,
        "missingIngredientIds": [],
        "notes": None,
        "ingredientsNotes": None,
        "ingredients": [],
    }


def _apple_payload(**extra):
    """Green-score payload with a single apple (notes are generated for it)."""
    payload = {"ingredients": [build_ingredient_dict("i1", "apple", "en:apple")]}
    payload.update(extra)
    return payload


def test_notes_are_translated_in_english_by_default(agribalyse_index):
    """Without ``lang`` the notes are rendered in English (default)."""
    taxonomy = create_taxonomy(
        {
            "en:apple": create_taxonomy_node(
                "en:apple", properties={"agribalyse_food_code": {"en": "10001"}}
            )
        }
    )
    with patch_ingredients_taxonomy(taxonomy):
        response = client.post("/v1/green-score", json=_apple_payload())

    assert response.status_code == 200
    body = response.json()
    # the ingredient has no origin, so EPI/distance notes are generated
    notes = body["ingredientsNotes"]["i1"]
    epi_note = next(note for note in notes if note["id"] == "notes.epi.no_origin")
    assert epi_note["params"] == {}
    assert epi_note["icuTemplate"] == "EPI modifier: no origin provided, defaulting to world"
    assert epi_note["message"] == "EPI modifier: no origin provided, defaulting to world"


def test_notes_are_translated_in_french(agribalyse_index):
    """``lang: "fr"`` renders the notes in French, keeping the same ids."""
    taxonomy = create_taxonomy(
        {
            "en:apple": create_taxonomy_node(
                "en:apple", properties={"agribalyse_food_code": {"en": "10001"}}
            )
        }
    )
    with patch_ingredients_taxonomy(taxonomy):
        response = client.post("/v1/green-score", json=_apple_payload(lang="fr"))

    assert response.status_code == 200
    notes = response.json()["ingredientsNotes"]["i1"]
    epi_note = next(note for note in notes if note["id"] == "notes.epi.no_origin")
    assert "aucune origine fournie" in epi_note["message"]
    assert "aucune origine fournie" in epi_note["icuTemplate"]


def test_origin_note_params_use_localized_label_and_keep_id(agribalyse_index):
    """The API replaces the origin id with its localized label in the note params
    and keeps the raw id under ``originId``."""
    ingredients_taxonomy = create_taxonomy(
        {
            "en:apple": create_taxonomy_node(
                "en:apple", properties={"agribalyse_food_code": {"en": "10001"}}
            )
        }
    )
    origins_taxonomy = create_taxonomy(
        {"en:france": create_taxonomy_node("en:france", names={"en": "France", "fr": "France"})}
    )
    payload = {
        "ingredients": [build_ingredient_dict("i1", "apple", "en:apple", origin="en:france")]
    }
    with (
        patch_ingredients_taxonomy(ingredients_taxonomy),
        patch_origins_taxonomy(origins_taxonomy),
        # only the world fallback: the origin is "not found" and triggers the note
        patch_epi_modifiers({"en:world": 0.0}),
    ):
        response = client.post("/v1/green-score", json=payload)

    assert response.status_code == 200
    notes = response.json()["ingredientsNotes"]["i1"]
    epi_note = next(note for note in notes if note["id"] == "notes.epi.not_found")
    assert epi_note["params"] == {"origin": "France", "originId": "en:france"}
    assert "EPI score for origin France not found" in epi_note["message"]
    assert "en:france" not in epi_note["message"]
