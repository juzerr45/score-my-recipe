import { test, expect, type Page, type Locator } from '@playwright/test';

/**
 * The exact recipe text exercised by this test.
 * Keep in sync with server/tests/data/capture_parse_text.py.
 */
const RECIPE_TEXT = `1 pâte brisée (150g)
4 pommes bio
50g de sucre
30g de beurre origine France`;

/** Optional recipe metadata entered on the add view. */
const RECIPE_TITLE = 'Tarte aux pommes';
const RECIPE_DESCRIPTION = 'Une tarte aux pommes simple pour tester le titre et la description.';

/**
 * The pasted spreadsheet exercised by the CSV scenario.
 *
 * The rows match the recorded `parse_csv_recipe.json` fixture, and the
 * label/origin columns carry the same metadata as the text recipe so the
 * pinned green-score grade stays valid.
 */
const SPREADSHEET_TEXT = `Ingrédient\tQuantité\tUnité\tOrigine\tLabels
Pâte brisée\t1\tpièce\t\t
Pommes\t4\tpièce\t\tBio
Sucre\t50\tg\t\t
Beurre\t30\tg\tFrance\t`;

/**
 * Pinned expected letter grade.
 *
 * Captured against:
 *   - the recorded parse_text fixture (server/tests/data/parse_text_recipe.json)
 *   - the pinned OFF taxonomies (server/tests/data/taxonomies/)
 *   - the committed agribalyse.csv
 *
 * If this assertion fails after a fixture/taxonomy refresh, update the value
 * after verifying the new score is correct.
 */
const EXPECTED_LETTER_GRADE = 'A';

/**
 * Expected environmental-cost logo URL for the recorded OFF fixture
 * (`server/tests/data/fr_impact_score.json`).
 *
 * The integration backend mocks `api.off.get_environmental_impact` with this
 * fixture, ignoring the recipe actually sent: the panel always shows the
 * recorded values. The two ECS numbers are rounded to integers
 * (`Math.round`): ecsPerProduct 375.557 -> 376, ecsPer100gOr100ml
 * 68.283 -> 68. The static host is derived from `PUBLIC_OFF_BASE_URL`
 * (`world.` -> `static.`), which the e2e `.env` sets to the `.net` host.
 * Re-capture the fixture with `server/tests/data/capture_fr_impact_score.py`
 * and update these values together.
 */
const EXPECTED_ENV_LOGO_SRC =
	'https://static.openfoodfacts.net/images/environmental-cost/v1/376-68-g.svg';

/**
 * Select an origin for an ingredient by its position in the editor.
 *
 * The origin tag widget has no id, and the ingredient name input exposes its
 * value only as a property, so the row is addressed by index. Each editor row
 * carries `data-ingredient-row`, and each column a `data-cell` marker.
 *
 * @param page - The Playwright page.
 * @param ingredientIndex - Zero-based index of the ingredient row.
 * @param originLabel - The origin label to select (e.g. "France").
 */
async function selectOrigin(page: Page, ingredientIndex: number, originLabel: string) {
	const row = page.locator('[data-ingredient-row]').nth(ingredientIndex);
	const originColumn = row.locator('[data-cell="origin"]');
	const input = originColumn.locator('.dropdown input');
	await input.fill(originLabel);
	const suggestion = originColumn
		.locator('.dropdown-content button')
		.filter({ has: page.getByText(originLabel, { exact: true }) })
		.first();
	// The tag widget commits a suggestion on mousedown, before input blur.
	await expect(suggestion).toBeVisible({ timeout: 10_000 });
	await suggestion.dispatchEvent('mousedown');
}

/**
 * Click the "compute score" button and wait for the green-score response.
 *
 * @param page - The Playwright page.
 * @returns The green-score response (already awaited).
 */
async function recompute(page: Page) {
	const response = page.waitForResponse(
		(res) => res.url().endsWith('/v1/green-score') && res.request().method() === 'POST'
	);
	await page.getByRole('button', { name: 'Calculer le score' }).click();
	const result = await response;
	expect(result.ok()).toBe(true);
	return result;
}

/**
 * Open a collapsed `<details>` section, regardless of its current state.
 *
 * Setting the `open` attribute directly avoids toggling it closed when it is
 * already open (e.g. after the component re-rendered following a recompute).
 *
 * @param details - The `<details>` locator to open.
 */
async function openDetails(details: Locator) {
	await details.evaluate((element) => {
		(element as HTMLDetailsElement).open = true;
	});
}

test.describe('Recipe green-score integration', () => {
	// The test switches locale, parses a recipe (async API), and waits for the
	// auto-computed score (3s timer) — give it generous headroom.
	test.setTimeout(60_000);

	test('user opens the page in French, parses a recipe and sees the green score', async ({
		page
	}) => {
		// Keep the fixture-based flow independent of third-party assets and telemetry.
		await page.route('**/*', async (route) => {
			const { hostname } = new URL(route.request().url());
			if (hostname === 'localhost' || hostname === '127.0.0.1') {
				await route.continue();
			} else {
				await route.abort();
			}
		});

		// 1. Open the home page (default locale is English).
		await page.goto('/');
		// Wait for SvelteKit hydration so the onchange handler is attached.
		await page.waitForLoadState('networkidle');

		// 2. Switch the UI to French via the navbar language selector.
		//    svelte-i18n loads the French messages asynchronously, so we wait
		//    for the navbar link text to switch to French before proceeding.
		await page.locator('.locale-selector select').selectOption('fr-FR');

		// 3. Navigate to /add by clicking the "Notez une recette" navbar link.
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await expect(page).toHaveURL(/\/add$/);

		// 4. Fill the optional recipe metadata and the recipe text.
		await page.locator('#recipe-title').fill(RECIPE_TITLE);
		await page.locator('#recipe-description').fill(RECIPE_DESCRIPTION);
		await page.locator('#recipe-text').fill(RECIPE_TEXT);

		// 5. Submit the recipe (button label is French after the locale switch).
		await page.getByRole('button', { name: 'Noter la recette' }).click();

		// 6. Verify navigation to /score (client-side goto with ingredient state).
		await expect(page).toHaveURL(/\/score$/);

		// 7. Verify the recipe metadata carried over and drives the tab title.
		await expect(page).toHaveTitle(RECIPE_TITLE);
		await expect(page.locator('#recipe-title')).toHaveValue(RECIPE_TITLE);
		await expect(page.locator('#recipe-description')).toHaveValue(RECIPE_DESCRIPTION);

		// 7b. The recipe's wording and the environment match are separate, and
		//     both stay visible: the name comes from the parser ("pommes" for
		//     "4 pommes"), next to the taxonomy match it was scored against.
		//     This is what prevents "hiding" a match behind a different name.
		const firstRow = page.locator('[data-ingredient-row]').first();
		await expect(firstRow.locator('[id^="ingredient-name-"]')).toHaveValue('pâte brisée');
		// The environment-match selector sits next to the name; it is reachable by
		// its accessible name (the field's textbox), which stays valid even though
		// the visible caption is hidden behind the shared desktop header.
		await expect(
			firstRow.getByRole('textbox', { name: 'Correspondance environnementale' })
		).toBeVisible();

		// 8. Wait for the green-score logo to render.
		//    The GreenScore component renders an <img> whose alt attribute is the
		//    letter grade.  The score auto-computes after a 3s inactivity timer,
		//    so allow extra time for that plus the API round-trip.
		const scoreLogo = page.locator('img#green-score-logo');
		await expect(scoreLogo).toBeVisible({ timeout: 15_000 });

		// 9. Assert a valid letter grade is shown and matches the pinned value.
		const letterGrade = await scoreLogo.getAttribute('alt');
		expect(letterGrade).toMatch(/^(A\+|[A-F])$/);
		expect(letterGrade).toBe(EXPECTED_LETTER_GRADE);

		// A free-text certification is retained, but the score does not use it.
		const labels = page.locator('label[for^="ingredient-labels-"]').first().locator('..');
		const unsupportedLabel = 'Certification inventée';
		await labels.locator('input').fill(unsupportedLabel);
		await labels.locator('input').press('Enter');
		// The warning lives in a tooltip on a sign next to the labels label:
		// its screen-reader text carries the note message. Scope it to the labels
		// editor, since the summary table shows the same note in its own tooltip.
		const warning = page
			.locator('span.sr-only', {
				hasText: `Le label ${unsupportedLabel} n’a pas été pris en compte dans le Green-Score.`
			})
			.within(labels);
		await expect(warning).toBeAttached({ timeout: 15_000 });

		// The summary table also shows the same label greyed, with the note as a
		// tooltip, so the affected label is visible next to the other qualifiers.
		// The greyed copy is the one wrapped in a tooltip.
		// The summary table shows this label greyed (the existing label, styled)
		// with the note as a tooltip. It must appear exactly once, not as a
		// second greyed copy next to the normal label.
		const summaryTable = page.getByRole('table');
		// The existing label is a focusable button (no extra copy), so keyboard
		// users can reach it; the explanation is both the hover tooltip and a
		// real-text description referenced by aria-describedby.
		const greyedLabel = summaryTable.getByRole('button', { name: unsupportedLabel });
		await expect(greyedLabel).toBeVisible({ timeout: 15_000 });
		await expect(greyedLabel).toHaveCount(1);
		const tooltipSpan = greyedLabel.locator('..');
		await expect(tooltipSpan).toHaveClass(/tooltip/);
		await expect(tooltipSpan).toHaveAttribute(
			'data-tip',
			`Le label ${unsupportedLabel} n’a pas été pris en compte dans le Green-Score.`
		);
		const describedBy = await greyedLabel.getAttribute('aria-describedby');
		expect(describedBy).toBeTruthy();
		await expect(summaryTable.locator(`#${describedBy}`)).toHaveText(
			`Le label ${unsupportedLabel} n’a pas été pris en compte dans le Green-Score.`
		);

		await labels.getByRole('button', { name: `Remove tag "${unsupportedLabel}"` }).click();
		await expect(warning).toHaveCount(0);

		// 9. Assert the numeric score is also displayed (format: "XX.X/100").
		await expect(page.getByText(/\d+\.\d+\/100/)).toBeVisible();

		// 9b. The read-only summary table lists every non-empty ingredient
		//     with its name and weight (quantity as entered, unit label
		//     included; units show their symbol, e.g. "g").
		//     The ingredient cell also carries the taxonomy match on a second line,
		//     so match on the recipe's own wording as a substring.
		await expect(summaryTable.getByRole('cell', { name: /pâte brisée/ }).first()).toBeVisible();
		await expect(summaryTable.getByRole('cell', { name: '50 g', exact: true })).toBeVisible();

		// 11. Verify the metadata is still editable on the edit view and that the
		//     tab title follows the edited value.
		const editedTitle = `${RECIPE_TITLE} (éditée)`;
		await page.locator('#recipe-title').fill(editedTitle);
		await expect(page.locator('#recipe-title')).toHaveValue(editedTitle);
		await expect(page).toHaveTitle(editedTitle);
	});

	test('an older ingredient search cannot replace the latest suggestions', async ({ page }) => {
		const firstRequest = Promise.withResolvers<void>();
		const releaseFirstSearch = Promise.withResolvers<void>();
		const ingredients = {
			ingredients: [
				{ id: 'en:egg', label: 'oeuf' },
				{ id: 'en:cream', label: 'creme' }
			]
		};
		let searchCount = 0;
		await page.route('**/*', (route) => {
			const { hostname } = new URL(route.request().url());
			return hostname === 'localhost' || hostname === '127.0.0.1'
				? route.continue()
				: route.abort();
		});
		await page.route('**/v1/ingredients?*', async (route) => {
			if (++searchCount === 1) {
				firstRequest.resolve();
				await releaseFirstSearch.promise;
			}
			await route.fulfill({ json: ingredients });
		});

		await page.goto('/');
		await page.waitForLoadState('networkidle');
		await page.locator('.locale-selector select').selectOption('fr-FR');
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await page.locator('#recipe-text').fill(RECIPE_TEXT);
		await page.getByRole('button', { name: 'Noter la recette' }).click();
		await expect(page).toHaveURL(/\/score$/);

		const ingredient = page.locator('[id^="ingredient-codified-"]').nth(2);
		const tag = ingredient.locator('span[title="Double-click to edit"]');
		await tag.dispatchEvent('dblclick');
		const input = ingredient.locator('input:focus');
		await input.fill('oeuf');
		await firstRequest.promise;

		await input.fill('creme');
		const cream = ingredient.getByRole('button', { name: 'creme', exact: true });
		await expect(cream).toBeVisible();
		const lateResponse = page.waitForResponse((response) =>
			response.url().includes('/v1/ingredients?')
		);
		releaseFirstSearch.resolve();
		await (await lateResponse).finished();
		await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => resolve(null))));

		await expect(ingredient.getByRole('button', { name: 'oeuf', exact: true })).toHaveCount(0);
		await expect(cream).toBeVisible();
		await input.press('ArrowDown');
		await input.press('Enter');
		await expect(tag).toHaveText('creme');
	});

	test('a delayed blur cannot save the next edit of a codified ingredient', async ({ page }) => {
		await page.route('**/*', (route) => {
			const { hostname } = new URL(route.request().url());
			return hostname === 'localhost' || hostname === '127.0.0.1'
				? route.continue()
				: route.abort();
		});
		await page.goto('/');
		await page.waitForLoadState('networkidle');
		await page.locator('.locale-selector select').selectOption('fr-FR');
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await page.locator('#recipe-text').fill(RECIPE_TEXT);
		await page.getByRole('button', { name: 'Noter la recette' }).click();
		await expect(page).toHaveURL(/\/score$/);
		await expect(page.locator('img#green-score-logo')).toBeVisible({ timeout: 15_000 });

		// Keep the second edit inside the first one's blur delay without racing the test runner.
		const clockStart = new Date('2030-01-01T00:00:00Z');
		await page.clock.install({ time: clockStart });
		await page.clock.pauseAt(new Date(clockStart.getTime() + 1000));

		// The fixture's sugar row already uses grams, which remain valid when the tag changes.
		const ingredient = page.locator('[id^="ingredient-codified-"]').nth(2);
		const ingredientFieldId = await ingredient.evaluate((element) => element.id);
		const ingredientId = ingredientFieldId.slice('ingredient-codified-'.length);
		const missingWarning = page
			.locator(`label[for="${ingredientFieldId}"]`)
			.getByText('Non comptabilisé', { exact: true });
		const tag = ingredient.locator('span[title="Double-click to edit"]');

		async function selectIngredient(label: string) {
			await tag.dispatchEvent('dblclick');
			const input = ingredient.locator('input:focus');
			await input.fill(label);
			await page.clock.runFor(180); // the previous edit's deferred blur save would have fired
			await expect(input).toBeFocused({ timeout: 1000 });
			await page.clock.runFor(340); // finish the autocomplete debounce
			const suggestion = ingredient
				.locator('.dropdown-content button')
				.filter({ has: page.getByText(label, { exact: true }) })
				.first();
			// The tag widget commits a suggestion on mousedown, before input blur.
			await suggestion.dispatchEvent('mousedown', undefined, { timeout: 5000 });
			await page.clock.runFor(130); // finish the outgoing edit's fade
			await expect(tag).toHaveText(label);
		}

		async function recompute() {
			const response = page.waitForResponse(
				(res) => res.url().endsWith('/v1/green-score') && res.request().method() === 'POST'
			);
			await page.getByRole('button', { name: 'Calculer le score' }).dispatchEvent('click');
			const result = await response;
			expect(result.ok()).toBe(true);
			return result;
		}

		await selectIngredient('crème fraîche');
		const creamScore = await recompute();
		expect((await creamScore.json()).missingIngredientIds).toContain(ingredientId);
		await expect(missingWarning).toBeAttached();

		await selectIngredient('œuf');
		const eggScore = await recompute();
		expect((await eggScore.json()).missingIngredientIds).not.toContain(ingredientId);
		await expect(missingWarning).toHaveCount(0);
	});

	test('origin modifiers defaulting to world are reported under the score, grouped per type', async ({
		page
	}) => {
		// Same offline setup as the main scenario.
		await page.route('**/*', (route) => {
			const { hostname } = new URL(route.request().url());
			return hostname === 'localhost' || hostname === '127.0.0.1'
				? route.continue()
				: route.abort();
		});
		await page.goto('/');
		await page.waitForLoadState('networkidle');
		await page.locator('.locale-selector select').selectOption('fr-FR');
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await page.locator('#recipe-text').fill(RECIPE_TEXT);
		await page.getByRole('button', { name: 'Noter la recette' }).click();
		await expect(page).toHaveURL(/\/score$/);
		await expect(page.locator('img#green-score-logo')).toBeVisible({ timeout: 15_000 });

		// The additional info section is folded by default; unfold it.
		const details = page.locator('details', { hasText: 'Informations complémentaires' });
		await openDetails(details);

		// The three ingredients without an origin are grouped on a single EPI line;
		// beurre (already "France") is not listed.
		const epiNoOrigin = details.locator('li', {
			hasText: /^Modificateur EPI : aucune origine fournie.*\(pâte brisée, pommes, sucre\)$/
		});
		await expect(epiNoOrigin).toBeVisible({ timeout: 15_000 });

		// Selecting a country makes the distance modifier apply: with no origin,
		// it now has its own line listing the same ingredients.
		await page.locator('#country-select-bottom').selectOption('FR');
		await recompute(page);
		await openDetails(details);
		const distanceNoOrigin = details.locator('li', {
			hasText: /^Modificateur de distance : aucune origine fournie.*\(pâte brisée, pommes, sucre\)$/
		});
		await expect(distanceNoOrigin).toBeVisible();

		// Giving sucre an origin removes it from both "no origin" lists.
		// sucre is the third ingredient of the fixture recipe.
		await selectOrigin(page, 2, 'France');
		await recompute(page);
		await openDetails(details);
		await expect(
			details.locator('li', {
				hasText: /^Modificateur EPI : aucune origine fournie.*\(pâte brisée, pommes\)$/
			})
		).toBeVisible();
		await expect(
			details.locator('li', {
				hasText: /^Modificateur de distance : aucune origine fournie.*\(pâte brisée, pommes\)$/
			})
		).toBeVisible();
	});

	test('user pastes a spreadsheet, sees the detection preview and scores it', async ({ page }) => {
		// 1. Switch the UI to French, like the text scenario.
		await page.goto('/');
		await page.waitForLoadState('networkidle');
		await page.locator('.locale-selector select').selectOption('fr-FR');

		// 2. Open /add and select the spreadsheet tab.
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await expect(page).toHaveURL(/\/add$/);
		await page.getByRole('tab', { name: 'Tableur' }).click();

		// 3. Paste the table and parse it.
		await page.locator('#spreadsheet-text').fill(SPREADSHEET_TEXT);
		await page.getByRole('button', { name: 'Analyser le tableau' }).click();

		// 4. The detection report and preview are shown before scoring.
		await expect(page.getByRole('heading', { name: 'Tableau détecté' })).toBeVisible();

		// The separator and column detection details start collapsed:
		// they are only revealed by the "see details" summary.
		const columnsHeading = page.getByRole('heading', { name: 'Colonnes' });
		const showDetails = page.getByText('Voir les détails de la détection du tableau');
		const hideDetails = page.getByText('Masquer les détails de la détection du tableau');
		await expect(showDetails).toBeVisible();
		await expect(page.getByText('Tabulation')).toBeHidden();
		await expect(columnsHeading).toBeHidden();

		// 5. Unfold the details: the summary label flips and both sections appear.
		await showDetails.click();
		await expect(hideDetails).toBeVisible();
		await expect(page.getByText('Tabulation')).toBeVisible();
		await expect(columnsHeading).toBeVisible();

		// 6. The ingredient preview stays visible regardless of the fold state.
		await expect(page.getByRole('heading', { name: 'Ingrédients à noter' })).toBeVisible();
		// The item unit is labelled with the ingredient name, so scope the
		// first match to the ingredient-name column.
		await expect(
			page.getByRole('cell', { name: 'pâte brisée', exact: true }).first()
		).toBeVisible();
		await expect(page.getByRole('cell', { name: 'Bio', exact: true }).first()).toBeVisible();
		await expect(page.getByRole('cell', { name: 'France', exact: true }).first()).toBeVisible();

		// 7. Continue to the score editor and verify the pinned grade.
		await page.getByRole('button', { name: 'Continuer vers la notation' }).click();
		await expect(page).toHaveURL(/\/score$/);

		const scoreLogo = page.locator('img#green-score-logo');
		await expect(scoreLogo).toBeVisible({ timeout: 15_000 });
		const letterGrade = await scoreLogo.getAttribute('alt');
		expect(letterGrade).toMatch(/^(A\+|[A-F])$/);
		expect(letterGrade).toBe(EXPECTED_LETTER_GRADE);
	});

	test('the environmental score panel appears only for France and shows the recorded logo', async ({
		page
	}) => {
		// Same offline setup as the main scenario: aborts every non-localhost
		// request. The logo is a static OFF image (blocked here), so we assert on
		// its `src` attribute rather than on image load.
		await page.route('**/*', (route) => {
			const { hostname } = new URL(route.request().url());
			return hostname === 'localhost' || hostname === '127.0.0.1'
				? route.continue()
				: route.abort();
		});
		await page.goto('/');
		await page.waitForLoadState('networkidle');
		await page.locator('.locale-selector select').selectOption('fr-FR');
		await page.getByRole('link', { name: 'Notez une recette' }).click();
		await page.locator('#recipe-text').fill(RECIPE_TEXT);
		await page.getByRole('button', { name: 'Noter la recette' }).click();
		await expect(page).toHaveURL(/\/score$/);

		// With no country (the default), the panel is not displayed at all.
		await expect(page.locator('#environmental-score-panel')).toHaveCount(0);

		// Selecting France mounts the panel. Before the 3s timer resolves, it
		// shows the pending message (no stale/blank logo).
		await page.locator('#country-select-bottom').selectOption('FR');
		const panel = page.locator('#environmental-score-panel');
		await expect(panel).toBeVisible();
		await expect(
			panel.getByText('Le score environnemental sera mis à jour bientôt…')
		).toBeVisible();

		// The environmental-score request is fired after the inactivity delay.
		const envResponse = page.waitForResponse(
			(res) => res.url().endsWith('/v1/fr-impact-score') && res.request().method() === 'POST'
		);
		const response = await envResponse;
		expect(response.ok()).toBe(true);

		// The logo is built from the recorded ECS values (rounded to integers).
		const logo = page.locator('img#environmental-score-logo');
		await expect(logo).toBeVisible({ timeout: 15_000 });
		await expect(logo).toHaveAttribute('src', EXPECTED_ENV_LOGO_SRC);

		// The caption repeats the (rounded) numbers with the per-100 basis.
		await expect(
			panel.getByText('Coût environnemental : 376 points pour la recette, 68 points pour 100g')
		).toBeVisible();

		// Switching the country away from France hides the panel again.
		await page.locator('#country-select-bottom').selectOption('ES');
		await expect(page.locator('#environmental-score-panel')).toHaveCount(0);
	});
});
