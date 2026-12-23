import { describe, it, expect } from 'vitest';
import { deflateSync } from 'fflate';
import { createEmptyIngredient, type Ingredient } from '$lib/types/ingredient';
import type { SavedRecipeInput } from '$lib/types/savedRecipe';
import { encodeBase64Url } from './base64url';
import {
	SHARED_RECIPE_PREFIX,
	buildSharedRecipeUrl,
	decodeSharedRecipe,
	encodeSharedRecipe
} from './sharedRecipe';

/** Build a valid, non-empty ingredient for share fixtures. */
function makeIngredient(overrides: Partial<Ingredient> = {}): Ingredient {
	return {
		...createEmptyIngredient(),
		id: 'ingredient-1',
		name: 'apple',
		weight: 150,
		quantityValue: 150,
		quantityUnit: { id: 'xx:g', label: 'g', isInTaxonomy: true },
		...overrides
	};
}

/** Build a valid recipe to share. */
function makeRecipe(overrides: Partial<SavedRecipeInput> = {}): SavedRecipeInput {
	return {
		title: 'Tarte aux pommes',
		description: 'A simple apple pie',
		ingredients: [makeIngredient()],
		country: 'FR',
		packaging: [],
		...overrides
	};
}

describe('sharedRecipe', () => {
	it('round-trips a recipe through encode and decode', () => {
		const recipe = makeRecipe({ country: null });
		const decoded = decodeSharedRecipe(encodeSharedRecipe(recipe));
		expect(decoded).toEqual(recipe);
	});

	it('prefixes the encoded payload with the version marker', () => {
		const encoded = encodeSharedRecipe(makeRecipe());
		expect(encoded.startsWith(SHARED_RECIPE_PREFIX)).toBe(true);
		// base64url: only A-Z a-z 0-9 - _
		expect(encoded.slice(SHARED_RECIPE_PREFIX.length)).toMatch(/^[A-Za-z0-9_-]+$/);
	});

	it('preserves UTF-8 characters (accents, emoji)', () => {
		const recipe = makeRecipe({
			title: 'Crème brûlée 🍮',
			description: 'Délicieux',
			ingredients: [makeIngredient({ name: 'pêche 🍑' })]
		});
		expect(decodeSharedRecipe(encodeSharedRecipe(recipe))).toEqual(recipe);
	});

	it('drops empty ingredient lines before encoding', () => {
		const recipe = makeRecipe({
			ingredients: [makeIngredient(), createEmptyIngredient()]
		});
		const decoded = decodeSharedRecipe(encodeSharedRecipe(recipe));
		expect(decoded?.ingredients).toHaveLength(1);
		expect(decoded?.ingredients[0].name).toBe('apple');
	});

	it('builds an absolute share URL', () => {
		const url = buildSharedRecipeUrl('https://example.org', makeRecipe());
		expect(url.startsWith('https://example.org/score?shared=')).toBe(true);
		expect(url).toContain(SHARED_RECIPE_PREFIX);
	});

	describe('invalid inputs return null', () => {
		it('rejects null or empty input', () => {
			expect(decodeSharedRecipe(null)).toBeNull();
			expect(decodeSharedRecipe(undefined)).toBeNull();
			expect(decodeSharedRecipe('')).toBeNull();
		});

		it('rejects an unknown version prefix', () => {
			expect(decodeSharedRecipe('v2.abcdef')).toBeNull();
		});

		it('rejects non-base64url characters', () => {
			expect(decodeSharedRecipe(`${SHARED_RECIPE_PREFIX}not*vaild`)).toBeNull();
		});

		it('rejects valid base64url that is not valid deflate data', () => {
			expect(decodeSharedRecipe(`${SHARED_RECIPE_PREFIX}YWJjZA`)).toBeNull();
		});

		it('rejects valid deflate of invalid JSON', () => {
			// encodeSharedRecipe always prepends v1.; craft the inner payload by
			// encoding a string that is not a recipe object.
			const encoded = encodeSharedRecipe(makeRecipe());
			// sanity: the real one decodes
			expect(decodeSharedRecipe(encoded)).not.toBeNull();
			// a payload whose JSON is an array fails validation
			expect(decodeSharedRecipe(serializeRaw([1, 2, 3]))).toBeNull();
		});

		it('rejects a payload that fails schema validation', () => {
			expect(decodeSharedRecipe(serializeRaw({ title: 123 }))).toBeNull();
			expect(
				decodeSharedRecipe(serializeRaw({ title: 'ok', ingredients: 'nope', country: null }))
			).toBeNull();
		});
	});
});

/**
 * Compress an arbitrary JSON value the same way `encodeSharedRecipe` does, so
 * tests can exercise the "valid container, invalid content" paths.
 */
function serializeRaw(value: unknown): string {
	const json = JSON.stringify(value);
	return SHARED_RECIPE_PREFIX + encodeBase64Url(deflateSync(new TextEncoder().encode(json)));
}
