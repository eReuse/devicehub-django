// TODO move this tests to different files according to the feature they cover

import { test, expect, type Page } from '@playwright/test';
import { TEST_SITE, login, openMenu } from './helpers';

async function openFirstProduct(page: Page) {
    await page.goto(`${TEST_SITE}/dashboard/all`);
    await page.locator('tbody a').first().click();
}

async function openTab(page: Page, name: string) {
    await page.getByRole('main').getByRole('link', { name, exact: true }).click();
}

async function addProperty(page: Page, key: string, value: string) {
    await openTab(page, 'Properties');
    await page.getByRole('link', { name: 'New user property' }).click();
    await page.getByPlaceholder('Key').fill(key);
    await page.getByPlaceholder('Value').fill(value);
    await page.getByRole('button', { name: 'Save' }).click();
}

async function deleteProperty(page: Page, key: string) {
    await openTab(page, 'Properties');
    await page.getByRole('row', { name: key }).getByRole('button', { name: 'Delete' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('User property deleted successfully.');
}

test('Property: create key-value, edit key, edit value, delete property', async ({ page }) => {
    const last_log = '#log tbody tr:nth-child(1) td:nth-child(2)'
    await login(page);
    await openFirstProduct(page);

    // new property; key: init1, value: 1
    await addProperty(page, 'init1', '1');
    await expect(page.getByRole('alert')).toContainText('Property successfully added.');
    await openTab(page, 'Log');
    await expect(page.locator(last_log)).toContainText('<Created> UserProperty: init1: 1');

    // edit property; key: init2, value: 1
    await openTab(page, 'Properties');
    await page.getByRole('row', { name: 'init1' }).getByRole('button', { name: 'Edit' }).click();
    await page.getByRole('dialog').getByLabel('Key').fill('init2');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByRole('alert')).toContainText('Property updated successfully.');
    await openTab(page, 'Log');
    await expect(page.locator(last_log)).toContainText('<Updated> UserProperty: init1: 1 to init2: 1');

    // edit property; key: init2, value: 2
    await openTab(page, 'Properties');
    await page.getByRole('row', { name: 'init2' }).getByRole('button', { name: 'Edit' }).click();
    await page.getByRole('dialog').getByLabel('Value').fill('2');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByRole('alert')).toContainText('Property updated successfully.');
    await openTab(page, 'Log');
    await expect(page.locator(last_log)).toContainText('<Updated> UserProperty: init2: 1 to init2: 2');

    // delete property; key: init2, value: 2
    await deleteProperty(page, 'init2');
    await openTab(page, 'Log');
    await expect(page.locator(last_log)).toContainText('<Deleted> User Property: init2:2');
});

test('Property: duplication tests', async ({ page }) => {
    await login(page);
    await openFirstProduct(page);

    await addProperty(page, 'uniq1', '1');
    await expect(page.getByRole('alert')).toContainText('Property successfully added.');
    await addProperty(page, 'uniq1', '1');
    await expect(page.getByRole('alert')).toContainText('Property is already defined.');
    await page.getByRole('link', { name: 'Cancel' }).click();
    await deleteProperty(page, 'uniq1');
});

test('States: duplication tests', async ({ page }) => {
    const row = (state: string) => page.getByRole('row').filter({ has: page.getByRole('cell', { name: state, exact: true }) });
    const addState = async (state: string) => {
        await page.getByRole('button', { name: 'New state' }).click();
        await page.getByRole('textbox', { name: 'State' }).fill(state);
        await page.getByRole('button', { name: 'Add state definition' }).click();
    };
    const editState = async (from: string, to: string) => {
        await row(from).getByRole('button', { name: 'Edit', exact: true }).click();
        await page.getByRole('dialog').getByRole('textbox', { name: 'State' }).fill(to);
        await page.getByRole('button', { name: 'Save Changes' }).click();
    };
    const deleteState = async (state: string) => {
        await row(state).getByRole('button', { name: 'Delete' }).click();
        await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click();
        await expect(page.getByRole('alert')).toContainText(`State definition: ${state}, has been deleted`);
    };

    await login(page);
    await openMenu(page, 'Admin', 'States');

    await addState('TEST_STATE');
    await expect(page.getByRole('alert')).toContainText('State definition successfully added.');
    await addState('TEST_STATE');
    await expect(page.getByRole('alert')).toContainText('State is already defined.');

    await editState('TEST_STATE', 'TEST_STATE_EDIT');
    await expect(page.getByRole('alert')).toContainText('State definition updated successfully.');
    await addState('TEST_STATE');
    await expect(page.getByRole('alert')).toContainText('State definition successfully added.');

    // rename to a name that already exists
    await editState('TEST_STATE_EDIT', 'TEST_STATE');
    await expect(page.getByRole('alert')).toContainText('State is already defined.');

    await deleteState('TEST_STATE_EDIT');
    await deleteState('TEST_STATE');
});

// TODO falta probar la parte de notas

// falta vista https://lab1.ereuse.org/dashboard/ con columna de state actual; si no hay None pero con un estilo diferente (cursiva y gris?)
