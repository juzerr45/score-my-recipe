<!--
  Recipe Editor Page

  Main page for creating and editing recipes.
  Holds the shared state (recipe metadata + ingredients + green-score) and
  orchestrates the computation. The row edition logic lives in
  `RecipeRowEditor` and the score display (logo + limitations) lives in
  `ScoreDisplay`.

  Features:
  - Editable recipe title and description at the top (metadata only, not scored)
  - Dynamic ingredient lines (adds new line when typing in the last empty line)
  - Computes the green-score automatically after a delay of inactivity or on demand
  - Saves recipes to localStorage through the save action, and can open a saved
    recipe from `/score?recipe=<id>` (loading handled by `createSavedRecipeSession`)
-->
<script lang="ts">
	import { _ } from '$lib/i18n';
	import { page } from '$app/state';
	import { replaceState } from '$app/navigation';
	import RecipePackagingEditor from '$lib/ui/RecipePackagingEditor.svelte';
	import type { RecipePackaging } from '$lib/types/recipePackaging';
	import RecipeRowEditor from '$lib/ui/RecipeRowEditor.svelte';
	import RecipeSummary from '$lib/ui/RecipeSummary.svelte';
	import ScoreDisplay from '$lib/ui/ScoreDisplay.svelte';
	import EnvironmentalScorePanel from '$lib/ui/EnvironmentalScorePanel.svelte';
	import CountrySelect from '$lib/ui/CountrySelect.svelte';
	import RecipeDetailsFields from '$lib/ui/RecipeDetailsFields.svelte';
	import SaveRecipeAction from '$lib/ui/SaveRecipeAction.svelte';
	import ShareRecipeAction from '$lib/ui/ShareRecipeAction.svelte';
	import { createEmptyIngredient } from '$lib/types/ingredient';
	import { addEmptyIngredientIfNeeded } from '$lib/types/ingredientsList';
	import type { IngredientsList } from '$lib/types/ingredientsList';
	import type { RecipeDraft } from '$lib/types/recipe';
	import type { SavedRecipe, SavedRecipeInput } from '$lib/types/savedRecipe';
	import { isIngredientNotEmpty, ingredientSignature } from '$lib/types/ingredient';
	import {
		computeGreenScore,
		type GreenScoreResponse,
		computeEnvironmentalScore,
		type EnvironmentalScoreResponse
	} from '$lib/api/recipe';
	import { environmentalScoreErrorKey } from '$lib/api/environmentalScoreError';
	import { getLocale as getLocaleKey } from '$lib/i18n';
	import { createSavedRecipeSession } from '$lib/stores/savedRecipeSession.svelte';

	/**
	 * Draft recipe coming from the `/add` page (passed via `goto` state).
	 * Empty when the editor is opened directly.
	 */
	const initialDraft = (page.state ?? {}) as Partial<RecipeDraft>;

	/**
	 * Initial ingredients from the draft. Falls back to a single empty line
	 * when no state is provided.
	 */
	function getInitialIngredients(): IngredientsList {
		const stateIngredients = initialDraft.ingredients;
		if (stateIngredients && stateIngredients.length > 0) {
			// we need an empty line at the end for the user to add new ingredients
			return addEmptyIngredientIfNeeded(stateIngredients);
		}
		return [createEmptyIngredient()];
	}
	let packaging = $state<RecipePackaging[]>(initialDraft.packaging ?? []);

	// --- Shared state -------------------------------------------------------
	// Recipe metadata: editable here and pre-filled from /add. It is not sent
	// to the score API and does not trigger a recomputation.
	let title = $state(initialDraft.title ?? '');
	let description = $state(initialDraft.description ?? '');

	// Recipe state - starts with one empty ingredient line, or with parsed ingredients from /add
	let ingredients = $state<IngredientsList>(getInitialIngredients());

	// Country the recipe is being cooked in (ISO 3166-1 alpha-2 code, or null).
	// Used to compute the distance modifier in the green-score.
	let country = $state<string | null>(null);

	// --- Green-score state -------------------------------------------------
	// The latest computed score response (null until computed or while loading).
	let greenScore = $state<GreenScoreResponse | null>(null);
	let isScoreLoading = $state(false);
	let scoreError = $state<string | null>(null);
	let currentScoreRequestController = $state<AbortController | null>(null);

	/**
	 * Signature of the ingredients' relevant fields plus the selected country,
	 * used to detect changes and reset the inactivity timer. The country is
	 * included because it influences the distance modifier (and thus the score).
	 */
	let ingredientsSignature = $derived(
		`${ingredients.map(ingredientSignature).join('|')}@${country ?? ''}@${JSON.stringify(packaging)}`
	);

	/**
	 * Total weight (in grams) of the non-empty ingredients sent to the backend.
	 */
	let totalWeight = $derived(
		ingredients.filter(isIngredientNotEmpty).reduce((sum, i) => sum + (i.weight ?? 0), 0)
	);

	/**
	 * Total weight (in grams) of the ingredients that were ignored by the
	 * backend (i.e. whose id appears in the missing list of the last response).
	 */
	let ignoredWeight = $derived.by(() => {
		if (!greenScore) return 0;
		const missing = new Set(greenScore.missingIngredientIds);
		return ingredients
			.filter((i) => missing.has(i.id))
			.reduce((sum, i) => sum + (i.weight ?? 0), 0);
	});

	/**
	 * Ingredient ids flagged as missing in the last computed score.
	 *
	 * Cleared while a recomputation is in flight (see `isScoreLoading`) so the
	 * highlight always reflects the currently displayed score, never a stale one.
	 */
	let missingIngredientIds = $derived(
		isScoreLoading || !greenScore ? [] : greenScore.missingIngredientIds
	);

	/**
	 * Per-ingredient notes of the last computed score, kept on display (not
	 * cleared while recomputing) so the greyed labels and additional info stay
	 * in sync with the score they explain. Null when no score is available yet.
	 */
	let ingredientsNotes = $derived(greenScore?.ingredientsNotes ?? null);

	/**
	 * Whether the last computed score reported a missing country
	 * (`notes.distance.no_country`), meaning the distance modifier defaulted to
	 * world for every ingredient. Drives the warning under the country selectors.
	 */
	let hasNoCountryNote = $derived(
		Object.values(ingredientsNotes ?? {}).some((notes) =>
			notes.some((note) => note.id === 'notes.distance.no_country')
		)
	);

	/**
	 * Signature of the last successful score computation. Used by the
	 * inactivity effect to skip a recomputation that would duplicate a fresh
	 * result (for example right after opening or saving a recipe).
	 */
	let lastComputedSignature = $state<string | null>(null);

	/**
	 * Whether the displayed score no longer belongs to the current recipe.
	 *
	 * True as soon as the ingredients or the country change, before the
	 * automatic recomputation even starts. While pending, the score is hidden
	 * (see `ScoreDisplay`) so it is never shown next to a recipe it doesn't
	 * match.
	 */
	let isScoreStale = $derived(
		greenScore !== null && ingredientsSignature !== lastComputedSignature
	);

	/** Inactivity delay (in ms) before the green-score is recomputed automatically. */
	const SCORE_INACTIVITY_DELAY = 3000;

	// --- Environmental-score state -----------------------------------------
	// The french environmental impact score is only computed for France, and
	// only shown when `country === 'FR'`. Its lifecycle mirrors the green-score
	// (3s inactivity delay, stale-request abort) but is fully independent, so a
	// slow or failing OFF call never blocks or aborts the green-score.
	let environmentalScore = $state<EnvironmentalScoreResponse | null>(null);
	let isEnvScoreLoading = $state(false);
	let envScoreError = $state<string | null>(null);
	let currentEnvRequestController = $state<AbortController | null>(null);

	/**
	 * Signature of the last successful environmental-score computation.
	 * Like the green-score, it lets the inactivity effect skip a recomputation
	 * that would duplicate a fresh result.
	 */
	let lastComputedEnvSignature = $state<string | null>(null);

	/** Whether the recipe has at least one non-empty ingredient to score. */
	let hasIngredients = $derived(ingredients.some(isIngredientNotEmpty));

	/** Whether the environmental-score panel applies: France only. */
	let showsEnvironmentalScore = $derived(country === 'FR' && hasIngredients);

	/**
	 * Whether the displayed environmental score no longer matches the current
	 * recipe, or has not been computed yet. The stale logo is hidden while
	 * pending so it is never paired with the wrong recipe.
	 */
	let isEnvScorePending = $derived(
		showsEnvironmentalScore &&
			!isEnvScoreLoading &&
			!envScoreError &&
			(environmentalScore === null || ingredientsSignature !== lastComputedEnvSignature)
	);

	// --- Saved-recipe session ----------------------------------------------

	/** Apply a stored or shared recipe to the editor and request a fresh score. */
	function onRecipeLoaded(recipe: SavedRecipeInput) {
		title = recipe.title;
		description = recipe.description;
		ingredients =
			recipe.ingredients.length > 0
				? addEmptyIngredientIfNeeded(recipe.ingredients)
				: [createEmptyIngredient()];
		country = recipe.country;
		packaging = recipe.packaging ?? [];
		greenScore = null;
		scoreError = null;
		lastComputedSignature = null;
		resetEnvironmentalScore();
		void fetchGreenScore();
	}

	/** Reset the editor to a blank draft when no saved recipe is selected. */
	function onBlankDraft() {
		// Stop an in-flight score so it cannot populate the new blank draft.
		currentScoreRequestController?.abort();
		currentScoreRequestController = null;
		isScoreLoading = false;
		title = '';
		description = '';
		ingredients = [createEmptyIngredient()];
		packaging = [];
		country = null;
		greenScore = null;
		scoreError = null;
		lastComputedSignature = null;
		resetEnvironmentalScore();
	}

	/**
	 * Tracks which saved recipe is open (`?recipe=<id>`) and exposes its id and
	 * title to the save action.
	 */
	const savedRecipeSession = createSavedRecipeSession({ onRecipeLoaded, onBlankDraft });

	// --- Score computation -------------------------------------------------

	/**
	 * Compute the green-score for the current ingredients.
	 *
	 * Guards against concurrent computations: only the result of the most recent
	 * call is applied, earlier (stale) results are discarded. Captures errors
	 * from the latest call only.
	 *
	 * @returns The fresh score response, or null when there is nothing to score,
	 *   the request failed, or it was aborted.
	 */
	async function fetchGreenScore(): Promise<GreenScoreResponse | null> {
		currentScoreRequestController?.abort(); // abort previous request
		// Only compute when there is at least one non-empty ingredient
		if (!ingredients.some(isIngredientNotEmpty)) {
			currentScoreRequestController = null;
			isScoreLoading = false;
			greenScore = null;
			scoreError = null;
			return null;
		}
		const requestController = new AbortController();
		currentScoreRequestController = requestController;
		isScoreLoading = true;
		scoreError = null;
		const signature = ingredientsSignature;
		try {
			const result = await computeGreenScore(ingredients, {
				country: country ?? undefined,
				lang: getLocaleKey(),
				signal: requestController.signal,
				packaging
			});
			greenScore = result;
			lastComputedSignature = signature;
			return result;
		} catch (e) {
			if (e instanceof DOMException && e.name === 'AbortError') return null;
			scoreError = e instanceof Error ? e.message : 'An error occurred';
			greenScore = null;
			return null;
		} finally {
			if (currentScoreRequestController === requestController) {
				currentScoreRequestController = null;
				isScoreLoading = false;
			}
		}
	}

	/**
	 * Compute the score that will be persisted with the recipe.
	 *
	 * Unlike `fetchGreenScore`, this is awaited by the save action and reports
	 * failures so the recipe can still be saved without a score.
	 */
	async function computeScoreForSave(signal: AbortSignal): Promise<{
		score: GreenScoreResponse | null;
		failed: boolean;
		aborted: boolean;
	}> {
		// Cancel an automatic recomputation: its result could otherwise arrive
		// after the fresh score and replace it.
		currentScoreRequestController?.abort();
		currentScoreRequestController = null;
		isScoreLoading = false;

		// The environmental score is not persisted: refresh it in the background
		// so the panel stays current without gating the save.
		refreshEnvironmentalScoreInBackground();

		if (!ingredients.some(isIngredientNotEmpty)) {
			greenScore = null;
			scoreError = null;
			lastComputedSignature = ingredientsSignature;
			return { score: null, failed: false, aborted: false };
		}

		const signature = ingredientsSignature;
		try {
			const score = await computeGreenScore(ingredients, {
				country: country ?? undefined,
				lang: getLocaleKey(),
				signal,
				packaging
			});
			greenScore = score;
			scoreError = null;
			lastComputedSignature = signature;
			return { score, failed: false, aborted: false };
		} catch (e) {
			if (e instanceof DOMException && e.name === 'AbortError') {
				return { score: null, failed: false, aborted: true };
			}
			greenScore = null;
			scoreError = e instanceof Error ? e.message : 'An error occurred';
			return { score: null, failed: true, aborted: false };
		}
	}

	/**
	 * Abort any in-flight environmental-score request and clear its state.
	 *
	 * Called when the panel no longer applies (country left France), when a
	 * recipe is loaded or cleared, and on unmount, so a late response can never
	 * resurrect a score for a different recipe.
	 */
	function resetEnvironmentalScore() {
		currentEnvRequestController?.abort();
		currentEnvRequestController = null;
		isEnvScoreLoading = false;
		environmentalScore = null;
		envScoreError = null;
		lastComputedEnvSignature = null;
	}

	/**
	 * Compute the environmental score for the current ingredients, for France.
	 *
	 * Mirrors `fetchGreenScore`: guards against concurrent/outdated requests by
	 * only applying the most recent one. Does nothing when the panel does not
	 * apply (country is not France or there is nothing to score).
	 *
	 * @returns The fresh response, or null when not applicable, failed or aborted.
	 */
	async function fetchEnvironmentalScore(): Promise<EnvironmentalScoreResponse | null> {
		currentEnvRequestController?.abort(); // abort previous request
		if (country !== 'FR' || !ingredients.some(isIngredientNotEmpty)) {
			currentEnvRequestController = null;
			isEnvScoreLoading = false;
			return null;
		}
		const requestController = new AbortController();
		currentEnvRequestController = requestController;
		isEnvScoreLoading = true;
		envScoreError = null;
		const signature = ingredientsSignature;
		try {
			const result = await computeEnvironmentalScore(ingredients, {
				country,
				lang: getLocaleKey(),
				signal: requestController.signal,
				packaging
			});
			// Only commit when this request is still the current one: an aborted
			// request or a superseded one must not overwrite newer state.
			if (currentEnvRequestController === requestController && !requestController.signal.aborted) {
				if (signature === ingredientsSignature) {
					environmentalScore = result;
					lastComputedEnvSignature = signature;
				} else {
					// The recipe changed while the request was in flight without a
					// superseding request (e.g. a background refresh after save):
					// discard the stale result and reschedule, so the panel is never
					// left showing (or caching) a score for the wrong recipe.
					void fetchEnvironmentalScore();
				}
			}
			return result;
		} catch (e) {
			if (e instanceof DOMException && e.name === 'AbortError') return null;
			// Same ownership check: don't let a stale failure clobber fresh state.
			if (currentEnvRequestController === requestController && !requestController.signal.aborted) {
				if (signature === ingredientsSignature) {
					// Store the i18n key of a friendly message; the panel translates it
					// (never show the raw "Error 422: ..." to the user).
					envScoreError = environmentalScoreErrorKey(e);
					environmentalScore = null;
				} else {
					// as above, reschedule a fresh computation
					void fetchEnvironmentalScore();
				}
			}
			return null;
		} finally {
			if (currentEnvRequestController === requestController) {
				currentEnvRequestController = null;
				isEnvScoreLoading = false;
			}
		}
	}

	/**
	 * Refresh the environmental score in the background (not persisted).
	 *
	 * Used by the save flow: it must not delay nor gate the save, so the result
	 * is fire-and-forget and only applies when the panel is shown.
	 */
	function refreshEnvironmentalScoreInBackground() {
		if (showsEnvironmentalScore) {
			void fetchEnvironmentalScore();
		}
	}

	/**
	 * Compute every score the current recipe supports, on user request.
	 *
	 * The "Compute score" button reflects the green-score loading state only
	 * (the primary score); the environmental score loads independently.
	 */
	function computeAllScores() {
		void fetchGreenScore();
		if (showsEnvironmentalScore) {
			void fetchEnvironmentalScore();
		}
	}

	/**
	 * Handle a click on the "Compute score" button.
	 *
	 * Scrolls back up to the top band (recipe summary + score display) so the
	 * user immediately sees the result, then starts the computation.
	 */
	function handleComputeScore() {
		scrollToSummary();
		computeAllScores();
	}

	// Reset the inactivity timer whenever the ingredients change.
	// After the delay without edits, the score is recomputed automatically.
	$effect(() => {
		// Read the signature so the effect re-runs on any ingredient change
		void ingredientsSignature;
		const timer = setTimeout(() => {
			// Skip when the displayed score already matches the current content
			// (e.g. immediately after opening or saving a recipe).
			if (ingredientsSignature !== lastComputedSignature) {
				void fetchGreenScore();
			}
		}, SCORE_INACTIVITY_DELAY);
		return () => clearTimeout(timer);
	});

	// Same inactivity timer for the environmental score, but it only fires when
	// the panel applies (France + ingredients) and the result is outdated.
	$effect(() => {
		void ingredientsSignature;
		if (country !== 'FR' || !hasIngredients) {
			return;
		}
		const timer = setTimeout(() => {
			if (ingredientsSignature !== lastComputedEnvSignature) {
				void fetchEnvironmentalScore();
			}
		}, SCORE_INACTIVITY_DELAY);
		return () => clearTimeout(timer);
	});

	// --- Scroll to summary -------------------------------------------------

	/** Anchor id of the top band (recipe summary + score display). */
	const SUMMARY_ANCHOR_ID = 'recipe-summary';

	/**
	 * Smoothly scroll the top band (summary + score) into view.
	 *
	 * Scrolls the window explicitly (instead of `scrollIntoView`) so it works the
	 * same in every browser, and offsets by the sticky navbar height so the band
	 * is not hidden under it.
	 */
	function scrollToSummary() {
		if (typeof document === 'undefined') return;
		const target = document.getElementById(SUMMARY_ANCHOR_ID);
		if (!target) return;
		const navbarHeight =
			parseFloat(
				getComputedStyle(document.documentElement).getPropertyValue('--app-navbar-height')
			) || 0;
		const top = target.getBoundingClientRect().top + window.scrollY - navbarHeight - 16;
		window.scrollTo({ top: Math.max(top, 0) });
	}

	// Drop any environmental score when the panel stops applying (country left
	// France) so a stale score from another country is never kept around.
	$effect(() => {
		if (country !== 'FR' || !hasIngredients) {
			resetEnvironmentalScore();
		}
	});

	// Abort any in-flight score computation when leaving the page.
	$effect(() => {
		return () => {
			currentScoreRequestController?.abort();
			currentEnvRequestController?.abort();
		};
	});

	// --- Save flow ---------------------------------------------------------

	/**
	 * Sync the page after a successful save.
	 *
	 * The session now identifies the saved recipe, the dialog title becomes the
	 * editor title, and the URL points at the recipe so a refresh reopens it.
	 */
	function handleSaved(recipe: SavedRecipe) {
		savedRecipeSession.markSaved(recipe);
		title = recipe.title;
		replaceState(`/score?recipe=${encodeURIComponent(recipe.id)}`, {});
	}
</script>

<svelte:head>
	<title>{title.trim() || $_('recipe.title', { default: 'Recipe Editor' })}</title>
</svelte:head>

{#if savedRecipeSession.isLoading}
	<div class="mx-auto flex max-w-7xl justify-center px-4 py-20">
		<span class="loading loading-spinner loading-lg"></span>
	</div>
{:else}
	<div class="mx-auto max-w-7xl px-4 py-8">
		{#if savedRecipeSession.missingRecipe}
			<div class="alert alert-warning mb-6" role="alert">
				<span>
					{$_('recipe.saved_not_found', {
						default: 'This saved recipe could not be found. It may have been deleted.'
					})}
				</span>
			</div>
		{/if}

		<!-- Top band: read-only recipe summary (left) and score (right).
		     On mobile the summary column comes first (see the order utilities) so
		     the user can check the parsed ingredients before reading the score. -->
		<div
			id={SUMMARY_ANCHOR_ID}
			class="mb-8 flex scroll-mt-4 flex-col gap-4 lg:flex-row lg:items-start"
		>
			<!-- Right half: score -->
			<div class="order-2 flex flex-col gap-4 lg:order-2 lg:w-1/2">
				<!-- Country selector + save recipe, in a panel above the score -->
				<div class="bg-base-200 rounded-lg p-4">
					<div class="flex flex-wrap items-end gap-4">
						<CountrySelect
							bind:value={country}
							showNoCountryWarning={hasNoCountryNote}
							idSuffix="-top"
						/>
						<ShareRecipeAction
							{title}
							{description}
							{ingredients}
							{country}
							disabled={!ingredients.some(isIngredientNotEmpty)}
						/>
						<SaveRecipeAction
							{title}
							{description}
							{ingredients}
							{country}
							idSuffix="-top"
							savedRecipeId={savedRecipeSession.savedRecipeId}
							savedRecipeTitle={savedRecipeSession.savedRecipeTitle}
							computeFreshScore={computeScoreForSave}
							onsaved={handleSaved}
						/>
					</div>
				</div>

				<ScoreDisplay
					score={greenScore}
					{totalWeight}
					{ignoredWeight}
					{ingredientsNotes}
					{ingredients}
					isLoading={isScoreLoading}
					isPending={isScoreStale}
					error={scoreError}
				/>

				{#if showsEnvironmentalScore}
					<EnvironmentalScorePanel
						score={environmentalScore}
						isLoading={isEnvScoreLoading}
						isPending={isEnvScorePending}
						error={envScoreError}
					/>
				{/if}
			</div>

			<!-- Left half: read-only title, description and ingredients table -->
			<div class="order-1 lg:order-1 lg:w-1/2">
				<RecipeSummary
					{title}
					{description}
					{ingredients}
					{packaging}
					{missingIngredientIds}
					{ingredientsNotes}
				/>
			</div>
		</div>

		{#if savedRecipeSession.sharedRecipeInvalid}
			<div class="alert alert-warning mb-6" role="alert">
				<span>
					{$_('recipe.share.invalid', {
						default: 'This shared recipe link is invalid or corrupted.'
					})}
				</span>
			</div>
		{/if}

		<!-- Recipe details (editable title and description) -->
		<div class="mb-8">
			<h1 class="sr-only">{title.trim() || $_('recipe.title', { default: 'Recipe Editor' })}</h1>
			<RecipeDetailsFields bind:title bind:description headingTitle />
		</div>

		<!-- Ingredients List (row edition logic delegated to RecipeRowEditor) -->
		<RecipeRowEditor
			bind:ingredients
			{missingIngredientIds}
			ingredientNotes={isScoreLoading ? undefined : greenScore?.ingredientsNotes}
		/>

		<RecipePackagingEditor bind:packaging />

		<!-- Actions -->
		<div class="mt-6 flex flex-wrap items-end gap-4">
			<CountrySelect
				bind:value={country}
				showNoCountryWarning={hasNoCountryNote}
				idSuffix="-bottom"
			/>
			<button
				class="btn btn-primary"
				onclick={handleComputeScore}
				disabled={isScoreLoading || !ingredients.some(isIngredientNotEmpty)}
			>
				{#if isScoreLoading}
					<span class="loading loading-spinner loading-sm"></span>
				{/if}
				{$_('recipe.compute_score', { default: 'Compute score' })}
			</button>
			<ShareRecipeAction
				{title}
				{description}
				{ingredients}
				{packaging}
				{country}
				disabled={!ingredients.some(isIngredientNotEmpty)}
			/>
			<SaveRecipeAction
				{title}
				{description}
				{ingredients}
				{packaging}
				{country}
				idSuffix="-bottom"
				savedRecipeId={savedRecipeSession.savedRecipeId}
				savedRecipeTitle={savedRecipeSession.savedRecipeTitle}
				computeFreshScore={computeScoreForSave}
				onsaved={handleSaved}
			/>
		</div>
	</div>
{/if}
