<script lang="ts">
	import { _ } from '$lib/i18n';
	import Tags from '$lib/ui/Tags.svelte';
	import type { RecipePackaging } from '$lib/types/recipePackaging';

	let { packaging = $bindable([]) }: { packaging: RecipePackaging[] } = $props();

	function addPackaging() {
		packaging = [
			...packaging,
			{
				id: crypto.randomUUID(),
				numberOfUnits: 1,
				shape: null,
				material: null,
				recycling: null,
				quantityPerUnit: null,
				weightMeasured: null
			}
		];
	}

	function removePackaging(id: string) {
		packaging = packaging.filter((item) => item.id !== id);
	}
</script>

<section class="mt-8">
	<div class="mb-4 flex items-center justify-between">
		<h2 class="text-xl font-semibold">Packaging</h2>
		<button class="btn btn-sm btn-outline" onclick={addPackaging}>Add packaging</button>
	</div>

	{#each packaging as item (item.id)}
		<div class="border-base-300 mb-4 grid grid-cols-1 gap-3 rounded-lg border p-4 sm:grid-cols-2">
			<label class="form-control">
				<span class="label-text">Shape</span>
				<Tags
					tagtype="packaging_shapes"
					tags={item.shape ? [item.shape] : []}
					single
					restrictToSuggestions
					onChange={(tags) => (item.shape = tags[0] ?? null)}
				/>
			</label>

			<label class="form-control">
				<span class="label-text">Material</span>
				<Tags
					tagtype="packaging_materials"
					tags={item.material ? [item.material] : []}
					single
					restrictToSuggestions
					onChange={(tags) => (item.material = tags[0] ?? null)}
				/>
			</label>

			<label class="form-control">
				<span class="label-text">Recycling</span>
				<Tags
					tagtype="packaging_recycling"
					tags={item.recycling ? [item.recycling] : []}
					single
					restrictToSuggestions
					onChange={(tags) => (item.recycling = tags[0] ?? null)}
				/>
			</label>

			<label class="form-control">
				<span class="label-text">Number of units</span>
				<input class="input input-bordered" type="number" min="1" bind:value={item.numberOfUnits} />
			</label>

			<label class="form-control">
				<span class="label-text">Quantity per unit</span>
				<input class="input input-bordered" bind:value={item.quantityPerUnit} />
			</label>

			<label class="form-control">
				<span class="label-text">Measured weight (g)</span>
				<input
					class="input input-bordered"
					type="number"
					min="0.01"
					step="any"
					bind:value={item.weightMeasured}
				/>
			</label>

			<button class="btn btn-sm btn-error sm:col-span-2" onclick={() => removePackaging(item.id)}
				>Remove</button
			>
		</div>
	{/each}
</section>
