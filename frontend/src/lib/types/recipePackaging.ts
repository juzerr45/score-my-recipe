import type { TaxonomyItem } from './ingredient';

export type RecipePackaging = {
	id: string;
	numberOfUnits: number;
	shape: TaxonomyItem | null;
	material: TaxonomyItem | null;
	recycling: TaxonomyItem | null;
	quantityPerUnit: string | null;
	weightMeasured: number | null;
};
