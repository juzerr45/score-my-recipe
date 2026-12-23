/**
 * Ingredient type definitions for recipe management
 *
 * This module contains all type definitions and factory functions
 * for ingredient-related data structures.
 */

/**
 * A taxonomy item with id and localized label
 */
export interface TaxonomyItem {
	/**
	 * Taxonomy identifier, or `null` when the value is not in the taxonomy.
	 */
	id: string | null;
	/** Display label in the current language */
	label: string;
	/** Whether this item comes from the taxonomy (true) or is a custom user entry (false) */
	isInTaxonomy: boolean;
	/** Synonyms in the current language (used for matching; may be empty) */
	synonyms?: string[];
}

/**
 * A quantity unit: a TaxonomyItem with an optional short symbol (e.g. "g", "ml").
 * Mirrors the backend `UnitItem`.
 */
export interface UnitItem extends TaxonomyItem {
	/** Short symbol for compact display, absent when the taxonomy has no real symbol */
	symbol?: string | null;
}
/**
 * Represents a label/certification (e.g., organic, fair-trade)
 */
export type Label = TaxonomyItem;

/**
 * Represents an origin/country
 */
export type Origin = TaxonomyItem;

export interface CodifiedIngredient extends TaxonomyItem {
	id: string;
	isInTaxonomy: boolean;
}

/**
 * Represents a codified ingredient from taxonomy
 *
 * @deprecated Kept as an alias for readability at call sites; prefer
 * `CodifiedIngredient`.
 */
export type IngredientType = CodifiedIngredient;

/**
 * An ingredient suggestion returned by the autocomplete API (`/v1/ingredients`),
 * extending a TaxonomyItem with the EF-score presence flag.
 *
 * `hasEfScore` is true when the ingredient resolves (through its taxonomy node
 * and its parents) to an Agribalyse row carrying an EF score — i.e. it can be
 * counted in the green-score computation.
 */
export interface IngredientSuggestion extends TaxonomyItem {
	/** Whether the ingredient has an EF score (is scorable in the green-score). */
	hasEfScore: boolean;

	isFreshPlant?: boolean | null;
	isInSeason?: boolean | null;
}

/**
 * Represents a single ingredient in a recipe
 */
export interface Ingredient {
	/** Unique identifier for the ingredient */
	id: string;
	/**
	 * The recipe's own wording for this ingredient (free text)
	 * Independent from `codifiedIngredient` (user is in charge of having them match)
	 */
	name: string;
	/** Weight in grams (frozen from the parser's quantityG; read-only in the UI) */
	weight: number | null;
	/** Numeric value of the quantity as entered by the user (e.g. 2 for "2 kg") */
	quantityValue: number | null;
	/** Unit of the quantity, as a TaxonomyItem (a real unit, a free-text entry, or the 'item' sentinel) */
	/** Unit of the quantity, as a UnitItem (a real unit, a free-text entry, or the 'item' sentinel); real units may carry a short `symbol` for display */
	quantityUnit: UnitItem | null;
	/**
	 * The taxonomy ingredient the score is computed against.
	 * `null` means "no match yet": the user has to resolve it.
	 * Only real taxonomy suggestions may be stored here.
	 */
	codifiedIngredient: CodifiedIngredient | null;
	/** List of labels (e.g., organic, fair-trade) */
	labels: Label[];
	/** Whether the ingredient is a fresh fruit or vegetable (gates `isInSeason`) */
	isFreshPlant: boolean;
	/** Whether the ingredient is in season (only meaningful when `isFreshPlant` is true) */
	isInSeason: boolean;
	/** Origin countries/regions */
	origin: Origin | null;
}

/**
 * Generate a unique ID for ingredients
 * @returns A unique string identifier
 */
export function generateIngredientId(): string {
	return `ingredient-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
}

/**
 * Create a new empty ingredient with default values
 * @returns A new Ingredient object with empty/default values
 */
export function createEmptyIngredient(): Ingredient {
	return {
		id: generateIngredientId(),
		name: '',
		weight: null,
		quantityValue: null,
		quantityUnit: null,
		codifiedIngredient: null,
		labels: [],
		isFreshPlant: false,
		isInSeason: false,
		origin: null
	};
}

/**
 * Check if an ingredient is empty
 * @param ingredient - The ingredient to check
 * @returns True if the ingredient has no name
 */
export function isIngredientEmpty(ingredient: Ingredient): boolean {
	// isFreshPlant and isInSeason are default-false flags that don't make a
	// line "non-empty", so they are excluded from the emptiness check.
	// Note: weight is not tested because it is derived from quantityValue and quantityUnit, and is not user-editable.
	return (
		ingredient.name.trim() === '' &&
		ingredient.quantityValue == null &&
		ingredient.quantityUnit == null &&
		ingredient.codifiedIngredient == null &&
		ingredient.labels.length === 0 &&
		ingredient.origin === null
	);
}

/**
 * Check if an ingredient has content (has a name)
 * @param ingredient - The ingredient to check
 * @returns True if the ingredient has a name
 */
export function isIngredientNotEmpty(ingredient: Ingredient): boolean {
	return !isIngredientEmpty(ingredient);
}

/**
 * Compute a signature string for an ingredient's relevant fields.
 *
 * Used to detect changes and reset inactivity timers (e.g. before recomputing
 * the green-score). Only the fields that affect the score are included.
 *
 * @param ingredient - The ingredient to sign.
 * @returns A string uniquely identifying the ingredient's relevant content.
 */
export function ingredientSignature(ingredient: Ingredient): string {
	return `${ingredient.id}:${ingredient.name}:${ingredient.weight ?? ''}:${ingredient.quantityValue ?? ''}:${ingredient.quantityUnit?.id ?? ''}:${ingredient.codifiedIngredient?.id ?? ''}:${ingredient.isFreshPlant}:${ingredient.isInSeason}:${ingredient.origin?.id ?? ''}:${ingredient.labels.map((l) => l.id).join(',')}`;
}
