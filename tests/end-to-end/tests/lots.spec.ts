import { test, expect } from '@playwright/test';
import { login, openMenu, createLot } from './helpers';

test('Lot CRUD', async ({ page }) => {
    await login(page);

    // Create Lot
    await createLot(page, 'Entrada', 'Organizaci', 'Descripcion muy extensa');
    await expect(page.getByRole('alert')).toContainText('Lot created successfully.');

    // Edit Lot
    await openMenu(page, 'Lots', 'Entrada');
    await page.getByRole('row', { name: 'Organizaci' }).getByRole('link', { name: 'Edit' }).click();
    await page.getByPlaceholder('Name').fill('Organización');
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.getByRole('alert')).toContainText('Lot edited');

    // Delete Lot
    await openMenu(page, 'Lots', 'Entrada');
    await page.getByRole('row', { name: 'Organización' }).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Delete Selected' }).click();
    await expect(page.getByRole('heading', { name: 'Organización' })).toBeVisible();
    await page.getByRole('button', { name: 'Delete' }).click();
    await expect(page.getByRole('alert')).toContainText('deleted');
    await openMenu(page, 'Lots', 'Entrada');
    await expect(page.getByRole('row', { name: 'Organización' })).toHaveCount(0);
});

test('Search function', async ({ page }) => {
    //Searches for a demo loaded lot (orgC)
    await login(page);

    await openMenu(page, 'Lots', 'Entrada');
    await page.getByPlaceholder('Search by name or description').fill('orgC');
    await page.getByPlaceholder('Search by name or description').press('Enter');
    await expect(page.getByRole('link', { name: 'donante-orgB' })).toHaveCount(0);
    await page.getByRole('link', { name: 'donante-orgC' }).click();
});

test('Show archived', async ({ page }) => {
    await login(page);

    await openMenu(page, 'Lots', 'Entrada');
    await expect(page.getByRole('link', { name: 'donante-orgA' })).toHaveCount(0);
    await page.getByText(/Archived \(\d+\)/).click();
    await page.getByRole('link', { name: 'donante-orgA' }).click();
});

test('Sort by different columns', async ({ page }) => {
    await login(page);

    await openMenu(page, 'Lots', 'Entrada');
    await page.getByText(/All Lots \(\d+\)/).click();
    await expect(page.getByRole('link', { name: 'donante-orgA' })).toBeVisible();
    for (const column of ['Status', 'Lot Name', 'Description', 'Products', 'Created On', 'Created By']) {
        for (const order of ['ascending', 'descending']) {
            const previousUrl = page.url();
            await page.getByRole('columnheader', { name: column }).getByRole('link').click();
            await expect(page, `${column} ${order}`).not.toHaveURL(previousUrl);
            await expect(page.getByRole('link', { name: 'donante-orgA' })).toBeVisible();
        }
    }
});

test('Lot already exists', async ({ page }) => {
    await login(page);

    await createLot(page, 'Entrada', 'Duplicated lot');
    await createLot(page, 'Entrada', 'Duplicated lot');
    await expect(page.getByText('Lot name is already defined.')).toBeVisible();
});

test('Archive lot', async ({ page }) => {
    await login(page);

    await createLot(page, 'Entrada', 'Lot-to be archived');
    await openMenu(page, 'Lots', 'Entrada');
    await page.getByRole('row', { name: 'Lot-to be archived' }).getByRole('link', { name: 'Edit' }).click();
    await page.getByLabel('Archived').check();
    await page.getByRole('button', { name: 'Save' }).click();

    await openMenu(page, 'Lots', 'Entrada');
    await expect(page.getByRole('link', { name: 'Lot-to be archived' })).toHaveCount(0);
    await page.getByText(/Archived \(\d+\)/).click();
    await page.getByRole('link', { name: 'Lot-to be archived' }).click();
});

test('Select all and delete all', async ({ page }) => {
    // it empties the group, so do it in one that no other test uses
    await login(page);

    await createLot(page, 'Temporal', 'Lot to be deleted');
    await openMenu(page, 'Lots', 'Temporal');
    await page.locator('#select-all').check();
    await page.getByRole('button', { name: 'Delete Selected' }).click();
    await page.getByRole('button', { name: 'Delete' }).click();
    await expect(page.getByRole('alert')).toContainText('deleted');
    await openMenu(page, 'Lots', 'Temporal');
    // do not check the counter of active lots, it is cached for some minutes
    await expect(page.getByRole('link', { name: 'New lot' })).toBeVisible();
    await expect(page.locator('tbody').getByRole('link')).toHaveCount(0);
});
