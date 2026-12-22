import { test, expect, type Page } from '@playwright/test';
import { login, openMenu } from './helpers';

async function openEvidences(page: Page) {
    await login(page);
    await openMenu(page, 'Evidences', 'List of evidences');
    await expect(page.getByRole('heading', { name: 'Uploaded Evidences' })).toBeVisible();
}

// open the evidence in the first row: 1st column is its product, 2nd is the evidence
async function openFirstEvidence(page: Page) {
    await openEvidences(page);
    await page.locator('tbody tr').first().locator('td:nth-child(2) a').click();
    await expect(page.getByRole('link', { name: 'Download File' })).toBeVisible();
}

test('Show evidences list', async ({ page }) => {
    await openEvidences(page);
    await expect(page.locator('tbody tr').first()).toBeVisible();
});

test('Sort evidences by values', async ({ page }) => {
    await openEvidences(page);

    for (const column of ['Uploaded by', 'Upload Date']) {
        for (const order of ['ascending', 'descending']) {
            const previousUrl = page.url();
            await page.getByRole('columnheader', { name: column }).getByRole('link').click();
            await expect(page, `${column} ${order}`).not.toHaveURL(previousUrl);
            await expect(page.locator('tbody tr').first()).toBeVisible();
        }
    }
});

test('Display evidences uploaded by an user', async ({ page }) => {
    await openEvidences(page);

    await page.locator('tbody tr').first().getByRole('link', { name: '@example.org' }).click();
    await expect(page.getByText('Email').first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Uploaded Evidences' })).toBeVisible();
});

test('Display the device of an evidence', async ({ page }) => {
    await openEvidences(page);

    await page.locator('tbody tr').first().locator('td:nth-child(1) a').click();
    await expect(page.getByRole('link', { name: 'General details' })).toBeVisible();
    await page.getByRole('main').getByRole('link', { name: 'Evidences', exact: true }).click();
    await expect(page.locator('#evidences tbody tr').first()).toBeVisible();
});

test('Display evidences detail', async ({ page }) => {
    await openFirstEvidence(page);
    await expect(page.getByText('Uploaded by')).toBeVisible();
});

test('Change erasure server status', async ({ page }) => {
    await openFirstEvidence(page);

    await page.locator('#id_erase_server').check();
    await expect(page.getByText('It is an erase server')).toBeVisible();
    await page.locator('#id_erase_server').uncheck();
    await expect(page.getByText('It is not an erase server')).toBeVisible();
});

test('Create and delete alias', async ({ page }) => {
    await openEvidences(page);
    // a demo product that is in a lot, so it asks for confirmation
    await page.getByRole('row', { name: 'Demo Model 0025' }).locator('td:nth-child(2) a').click();

    await page.getByRole('button', { name: 'Alias' }).click();
    await page.locator('#alias-form').getByRole('textbox').fill('CUSTOMALIAS');
    await page.locator('#alias-form').getByRole('button', { name: 'Save' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Confirm' }).click();

    await page.getByRole('button', { name: 'Alias' }).click();
    await expect(page.locator('#alias-form').getByRole('textbox')).toHaveValue(/customalias/i);
    await page.locator('#alias-form').getByRole('button', { name: 'Delete' }).click();
    await page.locator('#deleteAliasModal').getByText('Delete', { exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('alias deleted');
});

test('Download Evidence', async ({ page }) => {
    await openFirstEvidence(page);

    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('link', { name: 'Download File' }).click();
    expect((await downloadPromise).suggestedFilename()).toContain('.json');
});
