<!--
  IngredientLine.svelte
  
  A single row component representing one ingredient in the recipe editor.
  Contains fields for: name, weight, codified ingredient, labels, fresh plant + seasonality, origin, and delete action.
  
  Props:
  - ingredient: The ingredient data object (bindable - changes propagate to parent)
  - ingredientsTaxonomy: List of codified ingredient options
  - labelsTaxonomy: List of available labels for autocomplete
  - countriesTaxonomy: List of countries for origin autocomplete
  - isLastItem: Whether this is the last item in the list (controls new line creation)
  - onDelete: Callback when delete button is clicked
-->
<script lang="ts">
	import type { components } from '../../api-schema';
	import { _ } from '$lib/i18n';
	import Tags from './Tags.svelte';
	import HelperTooltip from './HelperTooltip.svelte';
	import FieldLabel from './FieldLabel.svelte';
	import IconMdiDelete from '@iconify-svelte/mdi/delete';
	import IconMdiAlertOutline from '@iconify-svelte/mdi/alert-outline';
	import IconMdiLeaf from '@iconify-svelte/mdi/leaf';
	import IconMaterialSymbolsSunnyOutline from '@iconify-svelte/material-symbols/sunny-outline';
	import IconMaterialSymbolsCloudOutline from '@iconify-svelte/material-symbols/cloud-outline';
	import type {
		CodifiedIngredient,
		Ingredient,
		IngredientSuggestion,
		TaxonomyItem
	} from '$lib/types/ingredient';
	import { isIngredientEmpty, isIngredientNotEmpty } from '$lib/types/ingredient';
	import { createQuantityConvert, createCompatibleUnits } from './quantityConvert.svelte';
	import { parseRecipeText } from '$lib/api/recipe';
	import { getLocale } from '$lib/i18n';

	type Props = {
		// The ingredient data object (bindable): name, weight, etc.
		ingredient: Ingredient;
		isFirstItem?: boolean;
		isLastItem?: boolean;
		// Ingredient ids flagged as missing in the last computed green-score.
		missingIngredientIds?: string[];
		scoreNotes?: components['schemas']['Note'][];
		onDelete?: (id: string) => void;
		onNotEmpty?: () => void; // Optional callback for when line becomes non-empty
		// Called when focus enters this row, so the parent can track the row it should scroll from.
		onFocus?: (id: string) => void;
	};

	let {
		ingredient = $bindable(),
		isFirstItem = false,
		isLastItem = false,
		missingIngredientIds = [],
		scoreNotes = [],
		onDelete,
		onNotEmpty,
		onFocus
	}: Props = $props();

	/**
	 * Extra classes applied to every grid cell of this row.
	 *
	 * The row is `display: contents`, so no border can be drawn on the row box
	 * itself. Instead each cell of a non-first row gets a top border, which
	 * joins across the grid into one separator line. Restricted to `lg` because
	 * the mobile layout is already visually separated.
	 */
	let cellClasses = $derived(
		isFirstItem ? '' : 'lg:border-base-400 lg:border-t lg:border-dashed lg:pt-2'
	);

	/** Whether this ingredient was not accounted for in the last green-score. */
	let isMissing = $derived(missingIngredientIds.includes(ingredient.id));
	/** Notes explaining why some labels were not used in the last green-score. */
	let labelNotes = $derived(
		scoreNotes.filter((note) =>
			['notes.label_not_scored', 'notes.label_restricted'].includes(note.id)
		)
	);

	/** Distinct messages of ``labelNotes``, shown together in the label warning tooltip. */
	let labelNotesTip = $derived([
		...new Set(labelNotes.map((note) => note.message).filter(Boolean))
	] as string[]);

	// Track if this ingredient was empty when the component was created
	// This is used to detect when user starts typing in an empty last line
	let wasEmptyOnMount = $state(ingredient.name === '');
	let isNotEmpty = $derived(wasEmptyOnMount && isIngredientNotEmpty(ingredient));

	/** Whether a non-empty ingredient has a zero or missing quantity, which excludes
	 * it from score computation. The always-present empty line remains unflagged. */
	let isZeroWeight = $derived(
		isIngredientNotEmpty(ingredient) && (ingredient.weight === 0 || ingredient.weight == null)
	);

	// --- Quantity convert + compatible units (extracted) --------------------
	// The convert lifecycle (debounce, abort, last-converted guard) and the
	// compatible-units fetching live in a dedicated runes module so this
	// component stays focused on layout and presentation.
	const quantityState = createQuantityConvert(ingredient);
	const unitsState = createCompatibleUnits(ingredient);
	let nameParseTimer: ReturnType<typeof setTimeout>;
	let nameParseRequest = 0;

	// trigger onNotEmpty when isNoteEmpty becomes true
	$effect(() => {
		if (isNotEmpty && onNotEmpty) {
			onNotEmpty();
		}
	});

	/**
	 * Handle delete button click
	 */
	function handleDelete() {
		onDelete?.(ingredient.id);
	}

	/**
	 * Notify the parent when focus enters this row.
	 *
	 * `focusin` bubbles (unlike `focus`), so a single listener on the row root
	 * catches focus on any field inside it, which lets the parent reveal the
	 * mobile previous/next navigation for the ingredient being edited.
	 */
	function handleFocusIn() {
		onFocus?.(ingredient.id);
	}

	/**
	 * Toggle the "fresh fruit or vegetable" flag.
	 *
	 * When the ingredient is no longer a fresh plant, seasonality is reset to
	 * off-season (`false`): the seasonal state is meaningless without it.
	 */
	function toggleFreshPlant() {
		ingredient.isFreshPlant = !ingredient.isFreshPlant;
		if (!ingredient.isFreshPlant) {
			ingredient.isInSeason = false;
		}
	}

	/**
	 * Apply the "environment match" selected by the user.
	 *
	 * The field is suggestion-only (see `restrictToSuggestions` on the Tags
	 * input), and clearing it yields `null`: a match is always a real taxonomy
	 * node, "not matched" is never encoded as free text.
	 *
	 * The ingredient's own name is deliberately left untouched: editing the
	 * match never rewrites what the recipe says.
	 */
	function handleCodifiedIngredientChange(newTags: TaxonomyItem[]) {
		nameParseRequest++;

		const selected = newTags[0] ?? null;

		const tag: CodifiedIngredient | null =
			selected && selected.id !== null ? { ...selected, id: selected.id } : null;

		ingredient.codifiedIngredient = tag;

		if (tag && !ingredient.name.trim()) {
			ingredient.name = tag.label;
		}

		if (tag) {
			const suggestion = tag as IngredientSuggestion;
			ingredient.isFreshPlant = suggestion.isFreshPlant ?? false;
			ingredient.isInSeason = suggestion.isInSeason ?? false;
		} else {
			ingredient.isFreshPlant = false;
			ingredient.isInSeason = false;
		}
	}
	function handleIngredientNameInput() {
		clearTimeout(nameParseTimer);

		const name = ingredient.name.trim();
		const requestId = ++nameParseRequest;

		if (!name) return;

		nameParseTimer = setTimeout(async () => {
			try {
				const result = await parseRecipeText(name, getLocale().split('-')[0]);

				if (requestId !== nameParseRequest || ingredient.name.trim() !== name) {
					return;
				}

				if (ingredient.codifiedIngredient) return;

				const parsed = result.ingredients.length === 1 ? result.ingredients[0] : null;

				const match = parsed?.codifiedIngredient;

				if (parsed && match?.id) {
					ingredient.codifiedIngredient = {
						id: match.id,
						label: match.label,
						isInTaxonomy: true
					};

					ingredient.isFreshPlant = parsed.isFreshPlant ?? false;
					ingredient.isInSeason = parsed.isInSeason ?? false;
				}
			} catch (error) {
				console.error('Ingredient matching failed:', error);
			}
		}, 500);
	}
</script>

{#snippet nameLabel()}
	<FieldLabel
		text={$_('recipe.ingredient_name', { default: 'Ingredient name' })}
		for="ingredient-name-{ingredient.id}"
		help={$_('helpers.ingredient_name', {
			default:
				'The name as written in the recipe. It is never changed when you match the ingredient.'
		})}
		helpLabel={$_('helpers.more_info', { default: 'More information' })}
		class="lg:hidden"
	/>
{/snippet}

<!-- One grid row: the cells below are placed into the shared tracks
     defined by INGREDIENT_GRID_CLASSES on the parent (see RecipeRowEditor.svelte).
     Captions are only rendered on mobile (`lg:hidden`); from `lg` up the shared
     header row takes over. -->
<div
	class="contents"
	data-ingredient-row
	data-ingredient-id={ingredient.id}
	role="row"
	onfocusin={handleFocusIn}
>
	<!-- Mobile-only separator: spans both columns to draw a single clean dashed
	     line above each non-first row. On `lg` the per-cell top borders
	     (`cellClasses`) take over, so this element is hidden there. -->
	{#if !isFirstItem}
		<div
			class="border-base-400 col-span-2 border-t border-dashed lg:hidden"
			aria-hidden="true"
		></div>
	{/if}

	<!-- Ingredient name: the recipe's own wording, free text -->
	<div class="col-span-2 flex flex-col lg:col-span-1 {cellClasses}" data-cell="name">
		{@render nameLabel()}
		<input
			id="ingredient-name-{ingredient.id}"
			type="text"
			class="input input-bordered w-full"
			placeholder={$_('recipe.ingredient_name_placeholder', { default: 'e.g. Tomato' })}
			bind:value={ingredient.name}
			oninput={handleIngredientNameInput}
		/>
	</div>

	<!-- Match: the taxonomy ingredient used for the score ("environment match") -->
	<div class="col-span-2 flex flex-col lg:col-span-1 {cellClasses}" data-cell="match">
		<FieldLabel
			text={$_('recipe.codified_ingredient', { default: 'Environment match' })}
			for="ingredient-codified-{ingredient.id}"
			help={$_('helpers.codified_ingredient', {
				default:
					'The Open Food Facts / Agribalyse ingredient your recipe is matched against to compute the ' +
					'impact. Matching changes this field only: your ingredient name stays as you wrote it.'
			})}
			helpLabel={$_('helpers.more_info', { default: 'More information' })}
			error={isMissing}
			class="lg:hidden"
		>
			{#snippet icon()}
				{#if isMissing}
					<span class="sr-only">
						{$_('recipe.ingredient_not_accounted', { default: 'Not accounted' })}
					</span>
					<HelperTooltip
						tip={$_('recipe.ingredient_not_accounted_tooltip', {
							default:
								'We could not find a correspondence in our impact database for this ingredient'
						})}
						ariaLabel={$_('helpers.more_info', { default: 'More information' })}
					>
						{#snippet icon()}
							<IconMdiAlertOutline
								class="text-error h-4 w-4 shrink-0 transition-colors duration-200"
								aria-hidden="true"
							/>
						{/snippet}
					</HelperTooltip>
				{/if}
			{/snippet}
		</FieldLabel>
		<!-- Desktop-only icon: the caption lives in the header, but the missing
		     status must still be visible next to the widget. -->
		{#if isMissing}
			<span class="hidden lg:flex">
				<HelperTooltip
					tip={$_('recipe.ingredient_not_accounted_tooltip', {
						default: 'We could not find a correspondence in our impact database for this ingredient'
					})}
					ariaLabel={$_('recipe.ingredient_not_accounted', { default: 'Not accounted' })}
				>
					{#snippet icon()}
						<IconMdiAlertOutline
							class="text-error h-4 w-4 shrink-0 transition-colors duration-200"
							aria-hidden="true"
						/>
					{/snippet}
				</HelperTooltip>
			</span>
			<span class="sr-only">
				{$_('recipe.ingredient_not_accounted', { default: 'Not accounted' })}
			</span>
		{/if}
		<Tags
			tagtype="ingredients"
			id="ingredient-codified-{ingredient.id}"
			tags={ingredient.codifiedIngredient ? [ingredient.codifiedIngredient] : []}
			onChange={handleCodifiedIngredientChange}
			single={true}
			invalid={isMissing}
			restrictToSuggestions={true}
			selectListClasses="min-w-64"
		>
			{#snippet suggestionIcon(item)}
				<!-- Show a leaf icon for ingredients that have an EF score (are scorable
				     in the green-score). The snippet receives a TaxonomyItem from Tags;
				     for ingredients it is an IngredientSuggestion carrying hasEfScore. -->
				{@const suggestion = item as IngredientSuggestion}
				{#if suggestion.hasEfScore}
					<span
						title={$_('recipe.ingredient_scorable', {
							default: 'This ingredient can be counted in the green score'
						})}
					>
						<IconMdiLeaf class="h-4 w-4 shrink-0" aria-hidden="true" />
						<span class="sr-only">
							{$_('recipe.ingredient_scorable', {
								default: 'This ingredient can be counted in the green score'
							})}
						</span>
					</span>
				{/if}
			{/snippet}
		</Tags>
	</div>

	<!-- Quantity -->
	<div class="flex flex-col {cellClasses}" data-cell="quantity">
		<FieldLabel
			text={$_('recipe.quantity', { default: 'Quantity' })}
			for="ingredient-quantity-{ingredient.id}"
			class="lg:hidden"
		/>
		<input
			id="ingredient-quantity-{ingredient.id}"
			type="number"
			class="input input-bordered w-full"
			placeholder="0"
			bind:value={ingredient.quantityValue}
			min="0"
		/>
	</div>

	<!-- Unit -->
	<div class="flex flex-col {cellClasses}" data-cell="unit">
		<FieldLabel
			text={$_('recipe.unit', { default: 'Unit' })}
			for="ingredient-unit-{ingredient.id}"
			class="lg:hidden"
		/>
		<Tags
			tagtype="units"
			id="ingredient-unit-{ingredient.id}"
			tags={ingredient.quantityUnit ? [ingredient.quantityUnit] : []}
			onChange={(newTags) => {
				ingredient.quantityUnit = newTags[0] ?? null;
			}}
			single={true}
			minChars={0}
			selectListClasses="min-w-48"
			allowedItems={unitsState.compatibleUnits}
			restrictToSuggestions={true}
			tagLayout="inline"
		/>
	</div>

	<!-- Grams (non-editable display, converted via the API for non-gram units) -->
	<div class="flex flex-col {cellClasses}" data-cell="grams">
		<!-- Caption (mobile only): the shared header takes over from `lg` up, so
		     its error styling is only meaningful here. The status icon is rendered
		     once, outside the caption, to stay visible at every viewport. -->
		<FieldLabel
			text={$_('recipe.grams', { default: 'Grams' })}
			help={$_('helpers.grams', {
				default:
					'Quantity in grams, used for the green-score computation. ' +
					'Converted from the quantity and unit via the API for non-gram units.'
			})}
			helpLabel={$_('helpers.more_info', { default: 'More information' })}
			error={quantityState.convertError || (!quantityState.isConverting && isZeroWeight)}
			class="lg:hidden"
		/>
		<div class="flex h-10 w-full items-center gap-1.5">
			<div
				id="ingredient-grams-{ingredient.id}"
				class="text-sm {quantityState.convertError || (!quantityState.isConverting && isZeroWeight)
					? 'text-error'
					: 'text-base-content/70'}"
			>
				{#if quantityState.isConverting}
					<span class="loading loading-spinner loading-sm"></span>
				{:else}
					{ingredient.weight ?? 0}
				{/if}
			</div>
			{#if quantityState.convertError}
				<span class="sr-only">
					{$_('recipe.ingredient_conversion_error', { default: 'Conversion error' })}
				</span>
				<HelperTooltip
					tip={$_('recipe.ingredient_conversion_error_tooltip', {
						default:
							'The quantity could not be converted to grams for this unit. ' +
							'Try a different unit or quantity.'
					})}
					ariaLabel={$_('recipe.ingredient_conversion_error', {
						default: 'Conversion error'
					})}
				>
					{#snippet icon()}
						<IconMdiAlertOutline
							class="text-error h-4 w-4 shrink-0 transition-colors duration-200"
							aria-hidden="true"
						/>
					{/snippet}
				</HelperTooltip>
			{:else if !quantityState.isConverting && isZeroWeight}
				<span class="sr-only">
					{$_('recipe.ingredient_zero_quantity', { default: 'Zero quantity' })}
				</span>
				<HelperTooltip
					tip={$_('recipe.ingredient_zero_quantity_tooltip', {
						default:
							"This ingredient's quantity is 0g, so it cannot be taken into account in the calculation."
					})}
					ariaLabel={$_('recipe.ingredient_zero_quantity', { default: 'Zero quantity' })}
				>
					{#snippet icon()}
						<IconMdiAlertOutline
							class="text-error h-4 w-4 shrink-0 transition-colors duration-200"
							aria-hidden="true"
						/>
					{/snippet}
				</HelperTooltip>
			{/if}
		</div>
	</div>

	<!-- Labels -->
	<div class="col-span-2 flex flex-col lg:col-span-1 {cellClasses}" data-cell="labels">
		<FieldLabel
			text={$_('recipe.labels', { default: 'Labels' })}
			for="ingredient-labels-{ingredient.id}"
			help={$_('helpers.labels', {
				default:
					'Official certifications (e.g. Organic, Label Rouge, Fair Trade) that grant Green-Score bonuses.'
			})}
			helpLabel={$_('helpers.more_info', { default: 'More information' })}
		>
			{#snippet icon()}
				{#if labelNotesTip.length}
					<!-- A single warning icon for every viewport: it used to be
					     duplicated into a mobile copy inside the label and a desktop
					     copy beside it, which put the same warning message in the DOM
					     twice (breaking locators that scope the warning to the cell). -->
					<HelperTooltip
						tip={labelNotesTip.join('\n')}
						ariaLabel={$_('recipe.ingredient_labels_not_scored', {
							default: 'Some labels are not included in the Green-Score'
						})}
					>
						{#snippet icon()}
							<IconMdiAlertOutline
								class="text-warning h-4 w-4 shrink-0 transition-colors duration-200"
								aria-hidden="true"
							/>
						{/snippet}
					</HelperTooltip>
				{/if}
			{/snippet}
		</FieldLabel>
		<Tags tagtype="labels" bind:tags={ingredient.labels} selectListClasses="min-w-64" />
	</div>

	<!-- Fresh fruit/vegetable + seasonality -->
	<div class="col-span-2 flex flex-col lg:col-span-1 {cellClasses}" data-cell="fresh">
		<FieldLabel
			text={$_('recipe.fresh_plant', { default: 'Fresh fruit/veg' })}
			for="ingredient-fresh-{ingredient.id}"
			help={$_('helpers.seasonality', {
				default: 'Check if seasonal fruits and vegetables are produced in season for a score bonus.'
			})}
			helpLabel={$_('helpers.more_info', { default: 'More information' })}
			class="lg:hidden"
		/>
		<div class="flex min-h-10 items-center gap-2">
			<input
				id="ingredient-fresh-{ingredient.id}"
				type="checkbox"
				class="checkbox checkbox-primary"
				checked={ingredient.isFreshPlant}
				onchange={toggleFreshPlant}
				aria-labelledby="ingredient-fresh-label-{ingredient.id}"
				aria-label={$_('recipe.fresh_plant', { default: 'Fresh fruit/veg' })}
			/>
			{#if ingredient.isFreshPlant}
				<!-- Vertical selector: off-season (default, top) / in-season (bottom) -->
				<div
					class="join join-vertical"
					role="group"
					aria-label={$_('recipe.seasonality', { default: 'Seasonality' })}
				>
					<button
						type="button"
						class="btn btn-xs join-item"
						class:btn-active={!ingredient.isInSeason}
						aria-pressed={!ingredient.isInSeason}
						onclick={() => (ingredient.isInSeason = false)}
					>
						<IconMaterialSymbolsCloudOutline class="h-4 w-4" aria-hidden="true" />
						{$_('recipe.off_season', { default: 'Off season' })}
					</button>
					<button
						type="button"
						class="btn btn-xs join-item"
						class:btn-active={ingredient.isInSeason}
						aria-pressed={ingredient.isInSeason}
						onclick={() => (ingredient.isInSeason = true)}
					>
						<IconMaterialSymbolsSunnyOutline class="h-4 w-4" aria-hidden="true" />
						{$_('recipe.in_season', { default: 'In season' })}
					</button>
				</div>
			{/if}
		</div>
	</div>

	<!-- Origin -->
	<div class="col-span-2 flex flex-col lg:col-span-1 {cellClasses}" data-cell="origin">
		<FieldLabel
			text={$_('recipe.origin', { default: 'Origin' })}
			help={$_('helpers.origin', {
				default: 'Geographical origin of the ingredient, used to evaluate transportation impact.'
			})}
			helpLabel={$_('helpers.more_info', { default: 'More information' })}
			class="lg:hidden"
		/>
		<Tags
			tagtype="countries"
			tags={ingredient.origin ? [ingredient.origin] : []}
			onChange={(newTags) => {
				ingredient.origin = newTags[0] ?? null;
			}}
			single={true}
			selectListClasses="min-w-64"
			tagLayout="inline"
		/>
	</div>

	<!-- Delete Button -->
	<div class="col-span-2 flex items-end justify-end lg:col-span-1 {cellClasses}" data-cell="delete">
		{#if !(isLastItem && isIngredientEmpty(ingredient))}
			<button
				class="btn btn-circle btn-ghost btn-sm text-error"
				onclick={handleDelete}
				aria-label={$_('recipe.delete_ingredient', { default: 'Delete ingredient' })}
			>
				<IconMdiDelete class="h-5 w-5" />
			</button>
		{/if}
	</div>
</div>
