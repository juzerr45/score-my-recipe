<!--
  RecipeSummary.svelte

  Read-only summary of the recipe, shown in the left half of the top band of
  the score page: title, description, and a table listing one line per
  non-empty ingredient with its weight, its qualifiers (origin, labels and, for
  fresh plants, seasonality) and its warnings.

  Names, weights, the taxonomy label and qualifiers come from the editor state,
  so they update live as the user types. Warnings also take the last computed
  score into account (`missingIngredientIds`) to flag matched ingredients that
  the backend could not score; an unmatched or zero-quantity ingredient is
  flagged directly from the editor state.

  Props:
  - title: The recipe title (empty when not set yet).
  - description: The recipe description (empty when not set yet).
  - ingredients: The full editor ingredient list, including the trailing empty
    placeholder line; empty lines are filtered out here.
  - missingIngredientIds: Ingredient ids flagged as missing by the last computed
    score (empty while loading or before the first score). Used to render the
    "no environmental score" warning.
  - ingredientsNotes: Per-ingredient notes of the last computed score, keyed by
    ingredient id. Label notes are shown as greyed label names next to the
    normal ones, with the explanation as a tooltip.
-->
<script lang="ts">
	import { _ } from '$lib/i18n';
	import IconMaterialSymbolsSunnyOutline from '@iconify-svelte/material-symbols/sunny-outline';
	import IconMaterialSymbolsCloudOutline from '@iconify-svelte/material-symbols/cloud-outline';
	import MaterialSymbolsLocationOnOutline from '@iconify-svelte/material-symbols/location-on-outline';
	import type { RecipePackaging } from '$lib/types/recipePackaging';
	import MaterialSymbolsLabelOutline from '@iconify-svelte/material-symbols/label-outline';
	import MaterialSymbolsBrightnessAlertOutline from '@iconify-svelte/material-symbols/brightness-alert-outline';
	import type { components } from '../../api-schema';
	import type { Ingredient, TaxonomyItem } from '$lib/types/ingredient';
	import type { IngredientsList } from '$lib/types/ingredientsList';
	import { isIngredientNotEmpty } from '$lib/types/ingredient';
	import { getSummaryWarnings, type SummaryWarning } from './recipeSummaryWarnings';
	import { getLabelNoteMessages } from './summaryLabelNotes';

	type Props = {
		title?: string;
		description?: string;
		ingredients?: IngredientsList;
		packaging?: RecipePackaging[];
		missingIngredientIds?: string[];
		ingredientsNotes?: Record<string, components['schemas']['Note'][]> | null;
	};

	let {
		title = '',
		description = '',
		ingredients = [],
		packaging = [],
		missingIngredientIds = [],
		ingredientsNotes = null
	}: Props = $props();

	/**
	 * Sentinel unit id used for countable ingredients (e.g. "1 egg"):
	 * see ITEM_UNIT in the backend `api/types.py`.
	 */
	const ITEM_UNIT_ID = 'item';

	/**
	 * Build the label shown next to a quantity's unit.
	 *
	 * The "item" sentinel has no meaningful label, so it renders as a
	 * localized singular/plural word; every other unit renders as its label.
	 *
	 * Note: the backend currently returns a single localized label per unit
	 * (the requested-language label, falling back to "xx"). Preferring the
	 * neutral "xx" label when present (e.g. "g" rather than "gramme") needs
	 * `v1/units` to also expose the "xx" label — a later API change.
	 *
	 * @param unit - The unit stored on the ingredient.
	 * @param value - The quantity value, used to pick item vs items.
	 * @returns The label to display after the value.
	 */
	function unitDisplayLabel(unit: TaxonomyItem, value: number): string {
		if (unit.id === ITEM_UNIT_ID) {
			return value === 1
				? $_('recipe.summary_table.item', { default: 'item' })
				: $_('recipe.summary_table.items', { default: 'items' });
		}
		return unit.label;
	}

	/** Non-empty ingredients, in editor order. */
	let rows = $derived(ingredients.filter(isIngredientNotEmpty));

	/**
	 * Format an ingredient's weight for the table.
	 *
	 * Prefers the quantity as the user entered it (`value` + unit label),
	 * since that reads most naturally. Falls back to the computed grams when no
	 * unit is set, and to a dash when nothing is available.
	 *
	 * @param ingredient - The ingredient to format.
	 * @returns A short human-readable weight, or the "none" dash.
	 */
	function formatWeight(ingredient: Ingredient): string {
		const value = ingredient.quantityValue;
		const unit = ingredient.quantityUnit;
		if (value != null && unit) {
			return `${value} ${unitDisplayLabel(unit, value)}`;
		}
		if (ingredient.weight != null) {
			return `${ingredient.weight} g`;
		}
		return $_('recipe.summary_table.none', { default: '—' });
	}

	/**
	 * Unique DOM id for the screen-reader description of a greyed label.
	 *
	 * Built from the ingredient id and label name so the focusable label button
	 * can point `aria-describedby` at its own real-text explanation.
	 *
	 * @param ingredientId - The ingredient id.
	 * @param labelName - The label name.
	 * @returns A stable, unique element id.
	 */
	function labelNoteId(ingredientId: string, labelName: string): string {
		const safe = `${ingredientId}-${labelName}`.replace(/[^\w-]+/g, '-');
		return `summary-label-note-${safe}`;
	}

	/**
	 * Label to explanation messages for an ingredient, from its label notes.
	 *
	 * @param ingredientId - The ingredient id.
	 * @returns A map of label name to the messages explaining why it is greyed.
	 */
	function labelNotes(ingredientId: string): Map<string, string[]> {
		return getLabelNoteMessages(ingredientsNotes?.[ingredientId]);
	}

	/**
	 * Label names to display for an ingredient.
	 *
	 * The editor's labels come first, in their order. Labels reported by a note
	 * but no longer present in the editor are appended, so a note is never
	 * silently dropped. Names are deduplicated.
	 *
	 * @param ingredient - The ingredient row.
	 * @returns The label names to render, in display order.
	 */
	function labelNames(ingredient: Ingredient): string[] {
		const names = ingredient.labels.map((label) => label.label);
		for (const name of labelNotes(ingredient.id).keys()) {
			if (!names.includes(name)) names.push(name);
		}
		return names;
	}

	/** Whether an ingredient has any qualifier to show. */
	function hasQualifiers(ingredient: Ingredient): boolean {
		return (
			ingredient.origin !== null ||
			ingredient.labels.length > 0 ||
			(ingredient.isFreshPlant && true) ||
			labelNotes(ingredient.id).size > 0
		);
	}

	/** Localized message for a row warning. */
	function warningLabel(warning: SummaryWarning): string {
		return warning === 'zeroQuantity'
			? $_('recipe.summary_table.zero_quantity', { default: 'Zero quantity' })
			: $_('recipe.summary_table.no_environmental_score', {
					default: 'No environmental score'
				});
	}
</script>

<div class="bg-base-200 rounded-lg p-4">
	<h2 class="text-2xl font-bold break-words">
		{title.trim() || $_('recipe.summary_table.untitled', { default: 'Untitled recipe' })}
	</h2>
	<p class="text-base-content/70 mt-1 text-sm whitespace-pre-line">
		{description.trim() || $_('recipe.summary_table.no_description', { default: 'No description' })}
	</p>

	<div class="mt-4 overflow-x-auto">
		<table class="table-sm table">
			<thead>
				<tr>
					<th>{$_('recipe.summary_table.ingredient', { default: 'Ingredient' })}</th>
					<th>{$_('recipe.summary_table.weight', { default: 'Weight' })}</th>
					<th>{$_('recipe.summary_table.qualifiers', { default: 'Qualifiers' })}</th>
					<th>{$_('recipe.summary_table.warnings', { default: 'Warnings' })}</th>
				</tr>
			</thead>
			<tbody>
				{#if rows.length === 0}
					<tr>
						<td colspan="4" class="text-base-content/50">
							{$_('recipe.summary_table.no_ingredients', { default: 'No ingredients yet' })}
						</td>
					</tr>
				{:else}
					{#each rows as ingredient (ingredient.id)}
						{@const warnings = getSummaryWarnings(ingredient, missingIngredientIds)}
						<tr>
							<td>
								<span class="block">{ingredient.name}</span>
								{#if ingredient.codifiedIngredient}
									<span class="text-base-content/70 block text-xs">
										{ingredient.codifiedIngredient.label}
									</span>
								{/if}
							</td>
							<td class="whitespace-nowrap">{formatWeight(ingredient)}</td>
							<td>
								{#if hasQualifiers(ingredient)}
									<span class="flex flex-wrap items-center gap-x-2 gap-y-1">
										{#if ingredient.origin}
											<MaterialSymbolsLocationOnOutline class="h-4 w-4" aria-hidden="true" />
											<span
												>{$_('recipe.origin', { default: 'Origin' })}:
												{ingredient.origin.label}</span
											>
										{/if}
										{#if labelNames(ingredient).length > 0}
											<MaterialSymbolsLabelOutline class="h-4 w-4" aria-hidden="true" />
											{@const noteMsgs = labelNotes(ingredient.id)}
											<span class="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
												{#each labelNames(ingredient) as labelName (labelName)}
													{@const messages = noteMsgs.get(labelName)}
													{#if messages?.length}
														<!-- This label did not contribute to the score: the existing
														     label, greyed, with the explanation shown on hover and
														     on keyboard focus (button + aria-describedby). -->
														{@const noteId = labelNoteId(ingredient.id, labelName)}
														<span class="inline-flex items-center">
															<span
																class="tooltip tooltip-top text-base-content/70 cursor-help whitespace-normal [&:before]:max-w-[160px] [&:before]:p-1.5 [&:before]:text-[0.65rem] [&:before]:leading-tight [&:before]:break-words [&:before]:whitespace-pre-wrap sm:[&:before]:max-w-[180px] sm:[&:before]:p-2 sm:[&:before]:text-xs"
																data-tip={messages.join('\n')}
															>
																<button
																	type="button"
																	class="cursor-help font-normal underline decoration-dotted"
																	aria-describedby={noteId}
																>
																	{labelName}
																</button>
															</span>
															<!-- Real-text description referenced by aria-describedby: the
															     daisyUI pseudo-element tooltip is not reliably announced. -->
															<span id={noteId} class="sr-only">
																{messages.join(' ')}
															</span>
														</span>
													{:else}
														<span>{labelName}</span>
													{/if}
												{/each}
											</span>
										{/if}
										{#if ingredient.isFreshPlant}
											<span class="inline-flex items-center gap-1">
												{#if ingredient.isInSeason}
													<IconMaterialSymbolsSunnyOutline class="h-4 w-4" aria-hidden="true" />
													{$_('recipe.in_season', { default: 'In season' })}
												{:else}
													<IconMaterialSymbolsCloudOutline class="h-4 w-4" aria-hidden="true" />
													{$_('recipe.off_season', { default: 'Off season' })}
												{/if}
											</span>
										{/if}
									</span>
								{:else}
									<span class="text-base-content/50">
										{$_('recipe.summary_table.none', { default: '—' })}
									</span>
								{/if}
							</td>
							<td>
								{#if warnings.length > 0}
									<ul class="flex flex-col gap-1">
										{#each warnings as warning (warning)}
											<MaterialSymbolsBrightnessAlertOutline class="h-4 w-4" aria-hidden="true" />
											<li><b>{warningLabel(warning)}</b></li>
										{/each}
									</ul>
								{:else}
									<span class="text-base-content/50">
										{$_('recipe.summary_table.none', { default: '—' })}
									</span>
								{/if}
							</td>
						</tr>
					{/each}
				{/if}
			</tbody>
		</table>
	</div>
	{#if packaging.length > 0}
		<section class="mt-4">
			<h3>Packaging</h3>
			{#each packaging as item (item.id)}
				<p>
					{item.numberOfUnits} ×
					{item.shape?.label ?? 'Unknown shape'} —
					{item.material?.label ?? 'Unknown material'}
				</p>
			{/each}
		</section>
	{/if}
</div>
