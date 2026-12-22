/**
 * @fileoverview Stateless sharing of a recipe through a URL.
 *
 * A share link carries the recipe itself in the `shared` query parameter, so it
 * works across browsers and devices with no server or localStorage involved:
 *
 *   /score?shared=v1.<base64url(deflate-raw(utf8-json))>
 *
 * The payload is a `SavedRecipeInput` (title, description, ingredients,
 * country) — the same content that is persisted for a saved recipe, minus the
 * local id, timestamps and score. The `v1.` prefix versions the format and lets
 * a future schema change reject old links cleanly instead of misreading them.
 *
 * Encode/decode are pure and synchronous so they are easy to unit-test.
 */
import { deflateSync, inflateSync } from 'fflate';
import type { SavedRecipeInput } from '$lib/types/savedRecipe';
import { isIngredientNotEmpty } from '$lib/types/ingredient';
import { parseRecipeInput } from '$lib/validation/recipeValidation';
import { decodeBase64Url, encodeBase64Url } from '$lib/share/base64url';

/** Version prefix of the encoded payload format. */
export const SHARED_RECIPE_PREFIX = 'v1.';

/** Query parameter name carrying the encoded recipe on the score page. */
export const SHARED_RECIPE_PARAM = 'shared';

/**
 * Encode a recipe for a share link.
 *
 * Empty ingredient lines are dropped, mirroring what is persisted for a saved
 * recipe, so a shared link round-trips to the same content.
 *
 * @param input - Recipe content to share.
 * @returns The `shared` query parameter value (including the version prefix).
 */
export function encodeSharedRecipe(input: SavedRecipeInput): string {
	const payload: SavedRecipeInput = {
		title: input.title,
		description: input.description,
		ingredients: input.ingredients.filter(isIngredientNotEmpty),
		country: input.country,
		packaging: input.packaging ?? []
	};
	const json = JSON.stringify(payload);
	const compressed = deflateSync(new TextEncoder().encode(json));
	return SHARED_RECIPE_PREFIX + encodeBase64Url(compressed);
}

/**
 * Decode a `shared` query parameter back into a recipe.
 *
 * Any problem (unknown version, bad base64url, failed inflation, invalid JSON,
 * or a payload failing validation) makes the whole link invalid, so the caller
 * can show a graceful error instead of hydrating a broken editor.
 *
 * @param param - Raw value of the `shared` query parameter.
 * @returns The decoded recipe, or null when the link is invalid.
 */
export function decodeSharedRecipe(param: string | null | undefined): SavedRecipeInput | null {
	// verify the version or return null
	if (!param || !param.startsWith(SHARED_RECIPE_PREFIX)) return null;

	try {
		const bytes = decodeBase64Url(param.slice(SHARED_RECIPE_PREFIX.length));
		const json = new TextDecoder().decode(inflateSync(bytes));
		return parseRecipeInput(JSON.parse(json));
	} catch {
		return null;
	}
}

/**
 * Build the full share URL for a recipe.
 *
 * @param origin - Absolute origin of the site (e.g. `location.origin`).
 * @param input - Recipe content to share.
 * @returns An absolute URL of the form `{origin}/score?shared=...`.
 */
export function buildSharedRecipeUrl(origin: string, input: SavedRecipeInput): string {
	const encoded = encodeSharedRecipe(input);
	return `${origin}/score?${SHARED_RECIPE_PARAM}=${encoded}`;
}
