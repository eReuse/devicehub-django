import { test, expect, type Page } from '@playwright/test';
import { TEST_SITE, login, openLot, assignToLots } from './helpers';

// when introducing a new test, use only temporarily to just enable that test
//
//test.only('NEW example', async ({ page }) => {
//    await login(page);
//    test.setTimeout(0)
//});

const LOT = 'donante-orgC';

// assign the first page of products to a lot; ends in the page of that lot
async function assignPageToLot(page: Page) {
    await login(page);
    await page.goto(`${TEST_SITE}/dashboard/all`);
    await page.locator('#select-all-checkbox').check();
    await assignToLots(page, 'Entrada', [LOT]);
    await openLot(page, 'Entrada', LOT);
    await expect(page.getByRole('heading', { level: 5 })).toContainText(LOT);
}

test('Devices assign/deassign to lot', async ({ page }) => {
    await assignPageToLot(page);
    await expect(page.getByRole('button', { name: 'Export All (10)' })).toBeVisible();

    //deassign devices
    await page.locator('#select-all-checkbox').check();
    await page.getByRole('button', { name: 'Unassign from lot' }).click();
    await expect(page.getByText('No products match your current filters')).toBeVisible();
});

test('Export devices', async ({ page }) => {
    await assignPageToLot(page);

    for (const format of ['.csv', '.xlsx']) {
        await page.getByRole('button', { name: 'Export All' }).click();
        const downloadPromise = page.waitForEvent('download');
        await page.getByRole('link', { name: format }).click();
        expect((await downloadPromise).suggestedFilename()).toContain(format);
    }
});

test('Bulk changed state', async ({ page }) => {
    await assignPageToLot(page);

    await page.locator('#select-all-checkbox').check();
    await page.getByRole('button', { name: 'Change state' }).click();
    await page.getByRole('button', { name: 'INSPECTED' }).click();
    await page.getByRole('button', { name: 'Confirm Local Change' }).click();
    await expect(page.getByRole('alert')).toContainText("State changed to 'INSPECTED' successfully for 10 products.");
    await expect(page.locator('tbody')).toContainText('INSPECTED');
});

test('Search', async ({ page }) => {
    await login(page);
    await page.goto(`${TEST_SITE}/dashboard/all`);

    const search = async (text: string) => {
        await page.getByPlaceholder('Search products (ID, serial').fill(text);
        await page.getByRole('button', { name: 'Search' }).click();
    };
    const rows = page.locator('tbody tr');

    //search by model
    await search('Demo Model 0025');
    await expect(rows).toHaveCount(1);
    const shortid = await rows.getByRole('link').first().innerText();

    //search by id
    await search(shortid);
    await expect(rows).toHaveCount(1);
    await expect(rows).toContainText('Demo Model 0025');

    //search by cpu
    await search('i7-4600U');
    await expect(rows).toHaveCount(2);

    //no results
    await search('this product does not exist');
    await expect(page.getByText('No products match your current filters')).toBeVisible();
});

test('Paginate devices', async ({ page }) => {
    await login(page);
    await page.goto(`${TEST_SITE}/dashboard/all`);

    const rows = page.locator('tbody tr');
    await expect(rows).toHaveCount(10);
    await page.getByLabel('Show').selectOption('20');
    await expect(rows).toHaveCount(20);
    // the demo data has more than 20 products and less than 50
    await page.getByLabel('Show').selectOption('50');
    await expect(rows).not.toHaveCount(20);
    await page.getByLabel('Show').selectOption('100');
    await expect(page).toHaveURL(/limit=100/);
    await page.getByLabel('Show').selectOption('10');
    await expect(rows).toHaveCount(10);
    await page.getByRole('link', { name: '2', exact: true }).click();
    await expect(page).toHaveURL(/page=2/);
});
