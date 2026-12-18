<!--
  ScoreDisplay.svelte

  Displays the computed green-score of a recipe: it wraps the `GreenScore` logo
  component and adds the surrounding context (loading state, error, and the
  summary of ingredients that were ignored by the backend computation).

  Props:
  - score: The full green-score response from the backend, or null.
  - totalIngredientCount: The total number of ingredients sent to the backend.
  - ignoredWeight: The total weight (in grams) of the ignored ingredients.
  - totalWeight: The total weight (in grams) of all sent ingredients.
  - ingredientsNotes: Per-ingredient notes of the last computed score, keyed by
    ingredient id. Some (EPI/distance origin fallbacks) are aggregated into one
    line per note type, listing the affected ingredients. `notes.distance.no_country`
    is recipe-wide and shown as a single line without listing ingredients.
  - ingredients: The editor ingredient list, used to resolve the names of the
    ingredients referenced by the aggregated notes.
  - isLoading: Whether the score is currently being computed.
  - isPending: Whether the displayed score would no longer match the current
    recipe (the content changed since the last computation). A score is never
    shown while pending, so the page and the displayed score always agree.
  - error: An error message, if the computation failed.
-->
<script lang="ts">
	import { _ } from '$lib/i18n';
	import GreenScore from './GreenScore.svelte';
	import { buildScoreBreakdown } from './scoreDetails';
	import { getAggregatedNotes, getNoCountryNoteMessage } from './aggregatedNotes';
	import type { GreenScoreResponse } from '$lib/api/recipe';
	import type { IngredientsList } from '$lib/types/ingredientsList';
	import type { components } from '../../api-schema';

	type Props = {
		score?: GreenScoreResponse | null;
		ignoredWeight?: number;
		totalWeight?: number;
		ingredientsNotes?: Record<string, components['schemas']['Note'][]> | null;
		ingredients?: IngredientsList;
		isLoading?: boolean;
		isPending?: boolean;
		error?: string | null;
	};

	let {
		score = null,
		ignoredWeight = 0,
		totalWeight = 0,
		ingredientsNotes = null,
		ingredients = [],
		isLoading = false,
		isPending = false,
		error = null
	}: Props = $props();

	/** Number of ignored ingredients. */
	let ignoredCount = $derived(score?.missingIngredientIds.length ?? 0);

	/** Percentage of the total weight that the ignored ingredients represent. */
	let ignoredWeightPercent = $derived(
		totalWeight > 0 ? Math.round((ignoredWeight / totalWeight) * 100) : 0
	);

	/** Sentence explaining the score computation, null when it cannot be built. */
	let breakdown = $derived(score ? buildScoreBreakdown(score) : null);

	/** Recipe-level notes, in backend order (empty when none). */
	let notes = $derived(score?.notes ?? []);

	/** Ingredient id to display name, for the aggregated notes. */
	let ingredientNames = $derived(new Map(ingredients.map((i) => [i.id, i.name])));

	/** Aggregated EPI/distance notes: one line per type, with affected ingredients. */
	let aggregatedNotes = $derived(getAggregatedNotes(ingredientsNotes, ingredientNames));

	let ignoredInfoCount = $derived(ignoredCount > 0 ? 1 : 0);

	/** Recipe-wide "no country" distance note message, null when not applicable. */
	let noCountryMessage = $derived(getNoCountryNoteMessage(ingredientsNotes));

	let noCountryInfoCount = $derived(noCountryMessage ? 1 : 0);

	/** Number of infos in the foldable section: the sentence, each note, and each aggregated note. */
	let infoCount = $derived(
		notes.length + aggregatedNotes.length + 1 + noCountryInfoCount + ignoredInfoCount
	);
</script>

<div class="bg-base-200 rounded-lg p-4">
	<h2 class="text-lg font-semibold">
		{$_('recipe.green_score', { default: 'Green Score' })}
	</h2>

	{#if isLoading}
		<div class="flex items-center gap-3 py-4">
			<span class="loading loading-spinner loading-lg"></span>
			<span>{$_('recipe.computing', { default: 'Computing score...' })}</span>
		</div>
	{:else if error}
		<div class="alert alert-error mt-2">
			<span>{error}</span>
		</div>
	{:else if isPending}
		<!-- The recipe changed since the last computation: hide the stale score
		     so a screenshot can never pair a score with the wrong recipe. -->
		<p class="text-base-content/70 mt-2 text-sm" aria-live="polite">
			{$_('recipe.score_pending', { default: 'Score will update soon…' })}
		</p>
	{:else if score?.letterGrade}
		<!-- Score logo + numeric score -->
		<div class="mt-2">
			<GreenScore letterGrade={score.letterGrade} numericScore={score.numericScore} />
		</div>

		<!-- Score computation details: folded by default -->
		{#if breakdown}
			<details class="group collapse-arrow bg-base-200 collapse mt-3">
				<summary class="collapse-title font-medium">
					{$_('recipe.score_details.title', {
						default: 'Additional information ({count})',
						values: { count: infoCount }
					})}
				</summary>
				<div class="collapse-content space-y-2">
					<ul class="list-disc space-y-1 pl-5 text-sm">
						<li>{breakdown}</li>
						<!-- Recipe-wide distance fallback: one line, never listing ingredients -->
						{#if noCountryMessage}
							<li>{noCountryMessage}</li>
						{/if}
						<!-- Ignored ingredients summary -->
						{#if ignoredInfoCount > 0}
							<li>
								<strong>{ignoredCount}</strong>
								{$_('recipe.ignored_ingredients', { default: 'ingredient(s) ignored' })}
								(<strong>{ignoredWeightPercent}%</strong>
								{$_('recipe.ignored_weight', { default: 'of total weight' })})
							</li>
						{/if}
						{#if notes.length > 0}
							{#each notes as note, index (index)}
								{#if note.message}
									<li>{note.message}</li>
								{/if}
							{/each}
						{/if}
						<!-- Aggregated per-type notes: message + affected ingredients in parentheses -->
						{#each aggregatedNotes as aggregated (aggregated.id + '-' + aggregated.message)}
							<li>
								{aggregated.message}
								<span class="text-base-content/70">({aggregated.ingredientNames.join(', ')})</span>
							</li>
						{/each}
					</ul>
				</div>
			</details>
		{/if}
	{:else if notes.some((note) => note.message)}
		<!-- No score, but the backend explains why (e.g. too much unscored weight) -->
		{#each notes as note, index (index)}
			{#if note.message}
				<p class="text-base-content/70 mt-2 text-sm">{note.message}</p>
			{/if}
		{/each}
	{:else}
		<p class="text-base-content/70 mt-2 text-sm">
			{$_('recipe.no_score', {
				default: 'No score available. Add ingredients with weights to compute the score.'
			})}
		</p>
	{/if}
</div>
