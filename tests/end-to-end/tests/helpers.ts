import { expect, type Page } from '@playwright/test';

export const TEST_SITE = process.env.TEST_SITE || 'http://127.0.0.1:8001'
export const TEST_USER = process.env.TEST_USER || 'user@example.org'
export const TEST_PASSWD = process.env.TEST_PASSWD || '1234'

// Selectors must not include the icon glyphs that playwright codegen records
//   (e.g. '<glyph> Admin'): they break when an icon changes or its font does not load

export async function fillLogin(page: Page, user: string, passwd: string) {
    await page.goto(TEST_SITE);
    await page.getByPlaceholder('Email address').fill(user);
    await page.getByPlaceholder('Password').fill(passwd);
    await page.getByPlaceholder('Password').press('Enter');
}

export async function login(page: Page, user = TEST_USER, passwd = TEST_PASSWD) {
    await fillLogin(page, user, passwd);
    await expect(page.locator('#sidebarMenu')).toBeVisible();
}

// open an entry of a collapsible section of the sidebar, e.g. ('Lots', 'Entrada')
export async function openMenu(page: Page, section: string, entry: string) {
    const sidebar = page.locator('#sidebarMenu');
    const link = sidebar.getByRole('link', { name: entry, exact: true });
    // the section of the current page is already expanded
    if (!await link.isVisible()) {
        await sidebar.getByRole('link', { name: section }).click();
    }
    await link.click();
}

export async function openLot(page: Page, group: string, lot: string) {
    await openMenu(page, 'Lots', group);
    await page.getByRole('link', { name: lot, exact: true }).click();
}

export async function createLot(page: Page, group: string, name: string, description = '') {
    await openMenu(page, 'Lots', group);
    await page.getByRole('link', { name: 'New lot' }).click();
    await page.getByLabel('Type').selectOption(group);
    await page.getByPlaceholder('Name').fill(name);
    await page.getByPlaceholder('Code').fill('Codigo');
    await page.getByPlaceholder('Description').fill(description);
    await page.getByRole('button', { name: 'Save' }).click();
}

// on a list of products with some selected: assign them to lots of a group
export async function assignToLots(page: Page, group: string, lots: string[]) {
    await page.getByRole('button', { name: 'Assign to lot' }).click();
    await page.getByRole('heading', { name: new RegExp(`^${group} \\(`) }).click();
    for (const lot of lots) {
        await page.getByRole('checkbox', { name: lot }).check();
    }
    await page.getByRole('button', { name: 'Assign', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('Products assigned to Lot.');
}
