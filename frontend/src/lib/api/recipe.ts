/**
 * @fileoverview Recipe API client
 *
 * This module wraps the calls to the Score My Recipe backend
 * (see `server/api/api.py`) so that Svelte components don't have
 * to deal with raw `fetch` calls and URL building.
 */

import type { components } from '../../api-schema';
import type { Ingredient, IngredientType, TaxonomyItem } from '$lib/types/ingredient';
import { generateIngredientId, isIngredientNotEmpty } from '$lib/types/ingredient';
import { env } from '$env/dynamic/public';
import type { IngredientsList } from '$lib/types/ingredientsList';
import type { RecipePackaging } from '$lib/types/recipePackaging';

/** Response schema for the `parse_text` endpoint, generated from the OpenAPI schema. */
export type RecipeParseResponse = components['schemas']['RecipeParseResponse'];

/** Response schema for the `parse_csv` endpoint, including its detection report. */
export type RecipeParseCsvResponse = components['schemas']['RecipeParseCsvResponse'];

/** Detection report returned by the `parse_csv` endpoint. */
export type CsvDetection = components['schemas']['CsvDetection'];

/** One column detected by the `parse_csv` endpoint. */
export type CsvColumn = components['schemas']['CsvColumn'];

/** Role inferred for a pasted spreadsheet column. */
export type CsvColumnRole = components['schemas']['CsvColumnRole'];

/** Single ingredient schema from the `parse_text` endpoint. */
export type RecipeIngredient = components['schemas']['RecipeIngredient'];

/** Request body schema for the green-score computation endpoint. */
export type GreenScoreRequest = Omit<components['schemas']['GreenScoreRequest'], 'packaging'> & {
	packaging: {
		numberOfUnits: number;
		shape: string | null;
		material: string | null;
		recycling: string | null;
		quantityPerUnit: string | null;
		weightMeasured: number | null;
	}[];
};
/** Response schema for the green-score computation endpoint. */
export type GreenScoreResponse = components['schemas']['GreenScoreResponse'];

/** Request body schema for the french environmental impact score endpoint. */
export type FrImpactScoreRequest = Omit<
	components['schemas']['FrImpactScoreRequest'],
	'packaging'
> & {
	packaging: {
		numberOfUnits: number;
		shape: string | null;
		material: string | null;
		recycling: string | null;
		quantityPerUnit: string | null;
		weightMeasured: number | null;
	}[];
};
/** Response schema for the french environmental impact score endpoint. */
export type EnvironmentalScoreResponse = components['schemas']['FrImpactScoreResponse'];

/** Response schema for the convert quantity endpoint. */
export type ConvertQuantityResponse = components['schemas']['ConvertQuantityResponse'];

/** Single origin schema from the `get_origins` endpoint. */
export type Origin = components['schemas']['Origin'];

/** Response schema for the `get_origins` endpoint. */
export type OriginsResponse = components['schemas']['OriginsResponse'];

/** Base URL of the Score My Recipe backend. */
const API_BASE_URL = env.PUBLIC_RECIPE_API_URL ?? '';

/**
 * Whether to ask the backend for debug info in its responses.
 *
 * Convenience for development: when the app is served from localhost, the
 * `fr-impact-score` request sets `debug: true`, so the network console shows
 * the OFF text and OFF's raw response. The frontend does not read that field.
 *
 * @returns True when the current hostname is a localhost one, false otherwise.
 */
export function shouldRequestDebug(): boolean {
	if (typeof location === 'undefined') {
		return false;
	}
	return location.hostname === 'localhost' || location.hostname.endsWith('.localhost');
}

/**
 * Parse a free-form recipe text and return the list of detected ingredients
 * with their quantities and taxonomy information.
 *
 * @param text - The raw recipe text to parse.
 * @param lang - The language code of the recipe text (e.g. `"fr"`).
 * @returns The parsed recipe response from the backend.
 * @throws {Error} If the backend responds with a non-2xx status code.
 */
export async function parseRecipeText(text: string, lang: string): Promise<RecipeParseResponse> {
	const response = await fetch(`${API_BASE_URL}/v1/parse_text`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ text, lang })
	});

	if (!response.ok) {
		throw new Error(`Error ${response.status}: ${response.statusText}`);
	}

	return (await response.json()) as RecipeParseResponse;
}

/**
 * Extract a user-facing error message from a failed API response.
 *
 * The backend returns translated `detail` strings for `parse_csv` errors.
 * Falling back to the HTTP status keeps unexpected responses understandable.
 *
 * @param response - The non-ok response.
 * @returns The detail string when present, otherwise a status summary.
 */
async function getErrorDetail(response: Response): Promise<string> {
	try {
		const data = (await response.json()) as { detail?: unknown };
		if (typeof data.detail === 'string') {
			return data.detail;
		}
	} catch {
		// Not a JSON body: fall through to the status summary.
	}
	return `Error ${response.status}: ${response.statusText}`;
}

/**
 * Parse a recipe pasted from a spreadsheet.
 *
 * The backend detects the separator, header row and column roles from the raw
 * pasted text; the response contains the same ingredients as `parse_text`
 * plus a detection report and non-fatal warnings.
 *
 * @param text - The raw spreadsheet clipboard text.
 * @param lang - The language code of the recipe (e.g. `"fr"`).
 * @returns The parsed ingredients and detection report.
 * @throws {Error} With the backend's translated detail when detection fails.
 */
export async function parseRecipeCsv(
	text: string,
	lang: string,
	signal?: AbortSignal
): Promise<RecipeParseCsvResponse> {
	const response = await fetch(`${API_BASE_URL}/v1/parse_csv`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ text, lang }),
		signal
	});

	if (!response.ok) {
		throw new Error(await getErrorDetail(response));
	}

	return (await response.json()) as RecipeParseCsvResponse;
}

/**
 * Convert a single API `RecipeIngredient` into the frontend `Ingredient` shape
 * used by the recipe editor.
 *
 * @param apiIngredient - The ingredient as returned by the backend.
 * @returns An `Ingredient` ready to be displayed in an `IngredientLine`.
 */
export function apiIngredientToIngredient(apiIngredient: RecipeIngredient): Ingredient {
	// The backend already distinguishes the recipe's wording (`name`) from the
	// taxonomy node it matched (`codifiedIngredient`, null when unmatched):
	// keep both as-is, never synthesize a match from the name.
	const codifiedIngredient: IngredientType | null = apiIngredient.codifiedIngredient
		? {
				id: apiIngredient.codifiedIngredient.id,
				label: apiIngredient.codifiedIngredient.label,
				isInTaxonomy: true
			}
		: null;

	// Pre-fill origin from the parsed text (e.g. "en:france").
	const origin: TaxonomyItem | null = apiIngredient.origins ?? null;

	const labels: TaxonomyItem[] = apiIngredient.labels ?? [];

	return {
		id: generateIngredientId(),
		name: apiIngredient.name,
		weight: apiIngredient.quantityG ?? null,
		quantityValue: apiIngredient.quantityValue ?? null,
		quantityUnit: apiIngredient.quantityUnit ?? null,
		codifiedIngredient,
		labels,
		origin,
		isFreshPlant: apiIngredient.isFreshPlant ?? false,
		isInSeason: apiIngredient.isInSeason ?? false
	};
}

/**
 * Convert a list of API `RecipeIngredient` into frontend `Ingredient` objects.
 *
 * @param apiIngredients - The list of ingredients as returned by the backend.
 * @returns A list of `Ingredient` ready to be displayed in the recipe editor.
 */
export function apiIngredientsToIngredients(apiIngredients: RecipeIngredient[]): Ingredient[] {
	return apiIngredients.map(apiIngredientToIngredient);
}

/**
 * Convert the frontend `Ingredient` shape into the API `RecipeIngredientInput`
 * payload expected by the green-score endpoint.
 *
 * The API requires a non-null `weight` (in grams); ingredients without a
 * weight are sent with a weight of 0 so the backend can flag them as missing.
 *
 * An ingredient without a match is sent with `codifiedIngredient: null`; the
 * backend then reports it as not accounted for, instead of us inventing a
 * free-text match from its name.
 *
 * @param ingredient - The frontend ingredient to convert.
 * @returns The ingredient payload ready to be sent to the backend.
 */
export function ingredientToGreenScoreInput(
	ingredient: Ingredient
): components['schemas']['RecipeIngredientInput'] {
	return {
		id: ingredient.id,
		name: ingredient.name,
		weight: ingredient.weight ?? 0,
		codifiedIngredient: ingredient.codifiedIngredient,
		labels: ingredient.labels,
		isFreshPlant: ingredient.isFreshPlant,
		isInSeason: ingredient.isInSeason,
		origin: ingredient.origin
	};
}

/**
 * Optional parameters for the green-score computation.
 */
export type ComputeGreenScoreOptions = {
	/**
	 * ISO 3166-1 alpha-2 country code (e.g. `"FR"`) of the country the recipe is
	 * being cooked in. Used by the backend to compute the distance modifier.
	 * When omitted, the distance defaults to "world".
	 */
	country?: string;
	/**
	 * Language code used by the backend to translate the notes (e.g. `"fr"`).
	 * When omitted, the backend default applies (`"en"`).
	 */
	lang?: string;
	/** Optional abort signal to cancel the in-flight request. */
	signal?: AbortSignal;
	packaging?: RecipePackaging[];
};

/**
 * Compute the green-score of a recipe by calling the backend endpoint.
 *
 * Only non-empty ingredients are sent, as empty lines are just placeholders for
 * the editor and carry no meaningful data.
 *
 * @param ingredients - The current list of ingredients in the editor.
 * @param options - Optional parameters (country code and abort signal).
 * @returns The green-score response from the backend.
 * @throws {Error} If the backend responds with a non-2xx status code.
 */
export async function computeGreenScore(
	ingredients: IngredientsList,
	options: ComputeGreenScoreOptions = {}
): Promise<GreenScoreResponse> {
	const { country, lang, signal, packaging = [] } = options;
	// maxUnscoredWeightRatio is left out so the backend default applies.
	const payload: Omit<GreenScoreRequest, 'maxUnscoredWeightRatio'> = {
		ingredients: ingredients.filter(isIngredientNotEmpty).map(ingredientToGreenScoreInput),
		packaging: packaging.map((item) => ({
			numberOfUnits: item.numberOfUnits,
			shape: item.shape?.id ?? null,
			material: item.material?.id ?? null,
			recycling: item.recycling?.id ?? null,
			quantityPerUnit: item.quantityPerUnit,
			weightMeasured: item.weightMeasured
		})),
		accountedWeights: 'scorable',
		country: country ?? null,
		...(lang ? { lang } : {})
	};
	return postScore<GreenScoreResponse>('/v1/green-score', payload, signal);
}

/**
 * Compute the french environmental impact score of a recipe.
 *
 * Reuses the same ingredient payload as the green-score (the endpoint takes
 * the same request shape without ``accountedWeights``). Only non-empty
 * ingredients are sent.
 *
 * @param ingredients - The current list of ingredients in the editor.
 * @param options - Optional parameters (country code, language and abort signal).
 * @returns The environmental impact response from the backend.
 * @throws {EnvironmentalScoreError} On a non-2xx response, carrying the HTTP
 *   status and the backend ``detail`` so callers can show a friendly message.
 */
export async function computeEnvironmentalScore(
	ingredients: IngredientsList,
	options: ComputeGreenScoreOptions = {}
): Promise<EnvironmentalScoreResponse> {
	const { country, lang, signal, packaging = [] } = options;
	const payload: FrImpactScoreRequest = {
		ingredients: ingredients.filter(isIngredientNotEmpty).map(ingredientToGreenScoreInput),
		packaging: packaging.map((item) => ({
			numberOfUnits: item.numberOfUnits,
			shape: item.shape?.id ?? null,
			material: item.material?.id ?? null,
			recycling: item.recycling?.id ?? null,
			quantityPerUnit: item.quantityPerUnit,
			weightMeasured: item.weightMeasured
		})),
		country: country ?? null,
		...(lang ? { lang } : {}),
		// Ask for the OFF text and raw response for inspection in the network
		// console, only when running on localhost (see `shouldRequestDebug`).
		...(shouldRequestDebug() ? { debug: true } : {})
	};
	const response = await fetch(`${API_BASE_URL}/v1/fr-impact-score`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(payload),
		signal
	});

	if (!response.ok) {
		// The backend explains the failure in a `detail` string (e.g.
		// "could not compute: ...", "could not parse ingredients: ...").
		let detail: string | null = null;
		try {
			const data = (await response.json()) as { detail?: unknown };
			if (typeof data.detail === 'string') detail = data.detail;
		} catch {
			// Not a JSON body: keep `detail` null and rely on the status.
		}
		throw new EnvironmentalScoreError(response.status, detail);
	}

	return (await response.json()) as EnvironmentalScoreResponse;
}

/**
 * Failure of the environmental-score computation.
 *
 * Carries the HTTP status and, when available, the backend ``detail`` message,
 * so the UI can map them to a user-friendly explanation instead of showing the
 * raw "Error 422: ..." (see `environmentalScoreErrorMessage`).
 */
export class EnvironmentalScoreError extends Error {
	constructor(
		readonly status: number,
		readonly detail: string | null
	) {
		super(`Error ${status}${detail ? `: ${detail}` : ''}`);
		this.name = 'EnvironmentalScoreError';
	}
}

/**
 * POST a score payload to the backend and parse the JSON response.
 *
 * Shared by the green-score and environmental-score clients, which only differ
 * in their endpoint path and payload.
 *
 * @param path - The endpoint path (e.g. ``/v1/green-score``).
 * @param payload - The JSON request body.
 * @param signal - Optional abort signal to cancel the in-flight request.
 * @returns The parsed response body.
 * @throws {Error} If the backend responds with a non-2xx status code.
 */
async function postScore<T>(path: string, payload: unknown, signal?: AbortSignal): Promise<T> {
	const response = await fetch(`${API_BASE_URL}${path}`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(payload),
		signal
	});

	if (!response.ok) {
		throw new Error(`Error ${response.status}: ${response.statusText}`);
	}

	return (await response.json()) as T;
}

/**
 * Fetch the list of available origins (countries) from the backend.
 *
 * @param lang - The language code for the origin labels (e.g. `"fr"`).
 * @returns The list of origins from the backend.
 * @throws {Error} If the backend responds with a non-2xx status code.
 */
export async function getOrigins(lang: string): Promise<Origin[]> {
	const response = await fetch(`${API_BASE_URL}/v1/origins?lang=${encodeURIComponent(lang)}`);

	if (!response.ok) {
		throw new Error(`Error ${response.status}: ${response.statusText}`);
	}

	const data = (await response.json()) as OriginsResponse;
	return data.origins;
}

/**
 * Convert a quantity given as ``(value, unit)`` to grams.
 *
 * Stateless GET endpoint: the backend converts the quantity using the OFF
 * taxonomies (conversion factors, densities, average weights). An
 * ``ingredientId`` is required for volume units (to look up density) and
 * for the ``item`` sentinel (to look up average weight per unit); it is
 * optional for mass units.
 *
 * The response is cacheable (Cache-Control: max-age=86400), so repeated
 * requests with the same parameters hit the browser cache.
 *
 * @param value - The numeric quantity (must be >= 0).
 * @param unit - A unit taxonomy id (e.g. ``xx:kg``) or the ``item`` sentinel.
 * @param ingredientId - Taxonomy id of the ingredient (required for volume
 *   and ``item`` units; ignored for mass units).
 * @param signal - Optional abort signal to cancel the in-flight request.
 * @returns The quantity converted to grams.
 * @throws {Error} If the backend responds with a non-2xx status code
 *   (HTTP 422 when the conversion is not supported, e.g. a volume unit
 *   without an ``ingredientId`` or an ingredient lacking density).
 */
export async function convertToG(
	value: number,
	unit: string,
	ingredientId?: string | null,
	signal?: AbortSignal
): Promise<number> {
	const params = new URLSearchParams({ value: String(value), unit });
	if (ingredientId) {
		params.set('ingredient_id', ingredientId);
	}
	const response = await fetch(`${API_BASE_URL}/v1/convert-quantity?${params.toString()}`, {
		signal
	});

	if (!response.ok) {
		throw new Error(`Error ${response.status}: ${response.statusText}`);
	}

	const data = (await response.json()) as ConvertQuantityResponse;
	return data.quantityG;
}
