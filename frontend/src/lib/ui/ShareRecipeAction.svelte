<!--
  ShareRecipeAction.svelte

  Share control for the score page: a "Share recipe" button that opens a small
  panel explaining how sharing works and offering a "Copy link" action.

  The link is stateless: it carries the recipe itself (`/score?shared=v1...`),
  so it works across browsers and devices with no server or localStorage
  involved. See `$lib/share/sharedRecipe`.

  The panel floats below the button (absolute positioning inside a relative
  wrapper) so it does not disturb the page's action row. It closes when the copy
  button is used, when the trigger is clicked again, or on Escape.
-->
<script lang="ts">
	import { _ } from '$lib/i18n';
	import type { IngredientsList } from '$lib/types/ingredientsList';
	import { buildSharedRecipeUrl } from '$lib/share/sharedRecipe';
	import type { RecipePackaging } from '$lib/types/recipePackaging';

	type Props = {
		/** Current editor title. */
		title: string;
		/** Current editor description. */
		description: string;
		/** Current editor ingredients. */
		ingredients: IngredientsList;
		/** Selected country code, or null. */
		country: string | null;
		packaging?: RecipePackaging[];
		/**
		 * Disable the trigger (e.g. no ingredients to share). A native tooltip
		 * explains why.
		 */
		disabled?: boolean;
	};

	let {
		title,
		description,
		ingredients,
		country,
		packaging = [],
		disabled = false
	}: Props = $props();

	/**
	 * Above this length, the copied URL is flagged as "very long": some chat and
	 * email clients truncate long URLs, which would break the link.
	 */
	const LONG_URL_THRESHOLD = 8000;

	/** Whether the explanation panel is open. */
	let open = $state(false);

	/** Readonly link shown in the panel, built lazily when the panel opens. */
	let shareUrl = $derived(open ? currentShareUrl() : null);

	// --- Toast state -------------------------------------------------------
	let toast = $state<{ message: string; type: 'success' | 'warning' } | null>(null);
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	/** Show a transient message after copying. */
	function showToast(message: string, type: 'success' | 'warning') {
		toast = { message, type };
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => {
			toast = null;
			toastTimer = null;
		}, 4000);
	}

	/** Build the share URL from the current editor content. */
	function currentShareUrl(): string {
		return buildSharedRecipeUrl(window.location.origin, {
			title,
			description,
			packaging,
			ingredients,
			country
		});
	}

	/** Open/close the explanation panel, rebuilding the link on open. */
	function togglePanel() {
		open = !open;
	}

	/**
	 * Copy the share URL to the clipboard and close the panel.
	 *
	 * The link is also shown in a readonly input so it can be selected manually
	 * if the Clipboard API is unavailable (insecure context, permission denied).
	 */
	async function copyLink() {
		const url = shareUrl || currentShareUrl();
		try {
			await navigator.clipboard.writeText(url);
			const long = url.length > LONG_URL_THRESHOLD;
			const copied = $_('recipe.share.copied', { default: 'Link copied' });
			const longMessage = $_('recipe.share.long', {
				default: 'This link is very long; some apps may truncate it.'
			});
			showToast(long ? `${copied} ${longMessage}` : copied, long ? 'warning' : 'success');
			open = false;
		} catch {
			showToast(
				$_('recipe.share.copy_manual', {
					default: 'Could not access the clipboard. Select and copy the link manually.'
				}),
				'warning'
			);
		}
	}

	/** Close the panel on Escape. */
	function handleKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') open = false;
	}

	// Clean up the toast timer when leaving the page.
	$effect(() => {
		return () => {
			if (toastTimer) clearTimeout(toastTimer);
		};
	});
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="relative">
	<button
		type="button"
		class="btn btn-secondary"
		onclick={togglePanel}
		{disabled}
		aria-expanded={open}
		aria-haspopup="dialog"
		title={disabled
			? $_('recipe.share.add_ingredients', { default: 'Add ingredients to share' })
			: undefined}
	>
		{$_('recipe.share.action', { default: 'Share recipe' })}
	</button>

	{#if open}
		<div
			class="bg-base-100 border-base-300 absolute top-full left-0 z-40 mt-2 w-80 rounded-lg border p-4 shadow-xl"
			role="dialog"
			aria-label={$_('recipe.share.action', { default: 'Share recipe' })}
		>
			<p class="text-sm">
				{$_('recipe.share.explanation', {
					default: 'Copy this link and send it to anyone so they can open and score this recipe.'
				})}
			</p>
			<input
				class="input input-sm mt-3 w-full font-mono text-xs"
				type="text"
				readonly
				value={shareUrl}
				aria-label={$_('recipe.share.link', { default: 'Share link' })}
				onclick={(e) => (e.currentTarget as HTMLInputElement).select()}
			/>
			<div class="mt-3 flex justify-end">
				<button type="button" class="btn btn-primary btn-sm" onclick={copyLink}>
					{$_('recipe.share.copy', { default: 'Copy link' })}
				</button>
			</div>
		</div>
	{/if}
</div>

{#if toast}
	<div class="toast toast-end toast-bottom z-50" role="status" aria-live="polite">
		<div class="alert {toast.type === 'success' ? 'alert-success' : 'alert-warning'} shadow-lg">
			<span>{toast.message}</span>
		</div>
	</div>
{/if}
