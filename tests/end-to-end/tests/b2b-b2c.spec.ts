import { test, expect } from '@playwright/test';
import { TEST_SITE, TEST_PASSWD, login, openLot, assignToLots } from './helpers';

// these tests are the steps of one flow: each one needs the previous ones
test.describe.configure({ mode: 'serial' });

const TEST_REFURBISHER_USER = process.env.TEST_REFURBISHER_USER || 'user@example.org'

const TEST_DONOR_USER = process.env.TEST_DONOR_USER || 'donor@example.org'
const TEST_CIRCUIT_USER = process.env.TEST_CIRCUIT_USER || 'circuit-manager@example.org'
const TEST_SHOP_USER = process.env.TEST_SHOP_USER || 'shop@example.org'
const TEST_BENEFICIARY_USER = process.env.TEST_BENEFICIARY_USER || 'beneficiary1@example.org'


test('B2B (1/2): Refurbisher creates lot', async ({ page }) => {
    await login(page, TEST_REFURBISHER_USER, TEST_PASSWD);

    // Refurbisher add products to donor's lot
    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('row').nth(2).getByRole('checkbox').check();

    await assignToLots(page, 'Entrada', ['donante-orgB']);

    // Add circularity manager
    await page.getByRole('link', { name: 'Subscriptions' }).click();
    await page.getByRole('button', { name: 'Add Subscription' }).click();
    await page.getByRole('textbox', { name: 'Email' }).click();
    await page.getByRole('textbox', { name: 'Email' }).fill('circuit-manager@example.org');
    await page.getByRole('radio', { name: 'Circuit Manager' }).check();
    await page.getByRole('button', { name: 'Subscribe' }).click();
    await expect(page.getByRole('cell', { name: 'circuit-manager@example.org' })).toBeVisible();

});

test('B2B (2/2): Circuit Manager', async ({ page }) => {
    await login(page, TEST_CIRCUIT_USER, TEST_PASSWD);

    await openLot(page, 'Entrada', 'donante-orgB');
    await page.getByRole('link', { name: 'Donor' }).click();
    await page.getByRole('textbox', { name: 'Email' }).fill('donor@example.org');
    await page.getByRole('button', { name: 'Add Donor' }).click();

    // For simplicity, right now, circularity manager does the donor
    //   role on this test

    const previousUrl = page.url();
    // TODO verify donor web URL is the same as email
    await page.getByRole('link', { name: 'Donor\'s web' }).click();
    // Donor accepts conformity
    await page.getByRole('link', { name: 'Accept' }).click();

    await page.goto(previousUrl);
    await page.getByRole('link', { name: 'Participants' }).click();
    // this is the "shield" that it is accepted
    await expect(page.locator('.bi-shield-check')).toBeVisible();
});

test('B2C (1/2): Refurbisher creates lot', async ({ page }) => {
    await login(page, TEST_REFURBISHER_USER, TEST_PASSWD);


    // Refurbisher add products to shop's lot
    await openLot(page, 'Entrada', 'donante-orgB');
    await page.locator('#select-all-checkbox').check();
    await assignToLots(page, 'Salida', ['beneficiario-org1', 'beneficiario-org3']);

    // Add shop for beneficiario-org1 (goes automatically when assign)
    await page.getByRole('link', { name: 'Subscriptions' }).click();
    await page.getByRole('button', { name: 'Add Subscription' }).click();
    await page.getByRole('radio', { name: 'Shop' }).check();
    await page.getByRole('textbox', { name: 'Email' }).fill('shop@example.org');
    await page.getByRole('button', { name: 'Subscribe' }).click();
    await expect(page.getByRole('cell', { name: 'shop@example.org' })).toBeVisible();

    // Add shop for beneficiario-org3
    await page.goto(TEST_SITE);
    await openLot(page, 'Salida', 'beneficiario-org3');
    await page.getByRole('link', { name: 'Subscriptions' }).click();
    await page.getByRole('button', { name: 'Add Subscription' }).click();
    await page.getByRole('textbox', { name: 'Email' }).fill('shop@example.org');
    await page.getByRole('radio', { name: 'Shop' }).check();
    await page.getByRole('button', { name: 'Subscribe' }).click();
    await expect(page.getByRole('cell', { name: 'shop@example.org' })).toBeVisible();

});

test('B2C (2/2): Shop', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);

    //await page.pause();
    await openLot(page, 'Salida', 'beneficiario-org1');
    // add beneficiary
    await page.getByRole('link', { name: 'Beneficiaries' }).click();
    await page.getByRole('button', { name: 'Add Beneficiary' }).click();
    await page.getByRole('textbox', { name: 'Email' }).fill('beneficiary1@example.org');
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('Beneficiary successfully added');

    // Shop assign products to beneficiary
    await page.locator('a').filter({ hasText: /^Products$/ }).last().click();
    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();
    await page.getByRole('link', { name: 'Assign' }).click();
    await expect(page.getByText('1 product(s) successfully assigned')).toBeVisible();

    // For simplicity, right now, shop does the beneficiary role on
    //   this test

    // Beneficiary accepts conformity
    const previousUrl = page.url();
    await page.getByRole('link', { name: 'Beneficiaries' }).nth(1).click();
    await page.getByRole('link', { name: 'web' }).click();
    await page.getByRole('link', { name: 'Accept' }).click();
    await page.goto(previousUrl);

    await page.getByRole('link', { name: 'Beneficiaries' }).nth(1).click();
    await expect(page.locator('.bi.bi-shield-check')).toBeVisible();

    await page.getByRole('table').getByRole('link', { name: 'Products' }).click();
    // Shop changes state
    //   change status to confirmed
    await page.locator('#id_form-0-status').selectOption('2');
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.getByRole('cell', { name: 'Confirmed' })).toBeVisible();

    // attempt to register a second product
    //
    await page.getByRole('link', { name: 'Products' }).click();
    await page.getByRole('row').nth(2).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();
    await page.getByRole('link', { name: 'Assign' }).click();
    await page.locator('#id_form-1-status').selectOption('2');
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.getByText('Successfully updated the status of 1 product(s).')).toBeVisible();

});

test('B2C: Prevent assigning already assigned products', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);
    //await page.pause();

    // go to a lot and select a product we KNOW is already assigned
    await openLot(page, 'Salida', 'beneficiario-org1');
    await page.getByRole('link', { name: 'Products' }).first().click();


    // select the first product in the lot (which B2C 2/2 just assigned to beneficiary@example.org)
    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();

    // assert the UI blocks it and shows the red warning card
    await expect(page.getByRole('heading', { name: '1 Products already assigned' })).toBeVisible();
    await expect(page.locator('.assign-device-warning')).toBeVisible();
    await expect(page.locator('div').filter({ hasText: /^beneficiary1@example\.org$/ })).toBeVisible();

    // create a SECOND beneficiary and try to steal the product
    await page.getByRole('button', { name: 'Add Beneficiary' }).click();
    await page.getByRole('textbox', { name: 'Email' }).fill('beneficiary2@example.org');
    await page.getByRole('button', { name: 'Add', exact: true }).click();

    await expect(page.getByText('Beneficiary saved, but NO products were assigned')).toBeVisible();
});


test('B2C: Empty session UI validation', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);

    await openLot(page, 'Salida', 'beneficiario-org1');

    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();

    // ensure session is cleared using the button
    await expect(page.getByRole('link', { name: 'Clear selection' })).toBeVisible();
    await page.getByRole('link', { name: 'Clear selection' }).click();
    await expect(page.getByRole('link', { name: 'Clear selection' })).toHaveCount(0);

    //TODO: improve test when merge is done

});


test('B2C: Allow assignment if product is returned ', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);

    await openLot(page, 'Salida', 'beneficiario-org1');

    await page.getByRole('link', { name: 'Beneficiaries' }).click();
    await page.getByRole('link', { name: 'Products' }).nth(1).click();
    await page.locator('#id_form-0-status').click();
    await page.locator('#id_form-0-status').selectOption('4');
    await page.getByRole('button', { name: 'Save' }).click();
    await page.getByRole('link', { name: 'Products' }).click();

    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();
    await page.getByRole('row', { name: 'beneficiary2@example.org' }).getByRole('link', { name: 'Assign' }).click();
    await expect(page.getByText('1 product(s) successfully')).toBeVisible();


});


test('B2C: Disallow rollback state if product was taken ', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);

    await openLot(page, 'Salida', 'beneficiario-org1');

    await page.getByRole('link', { name: 'Beneficiaries' }).click();

    await page.getByRole('link', { name: 'Products' }).nth(1).click();
    await page.locator('#id_form-0-status').selectOption('1');
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.getByText('Cannot change status. Product')).toBeVisible();


});

test('B2C: Disallow assignment over other lot', async ({ page }) => {
    await login(page, TEST_SHOP_USER, TEST_PASSWD);

    await openLot(page, 'Salida', 'beneficiario-org3');

    await page.getByRole('link', { name: 'Products' }).click();

    await page.getByRole('row').nth(1).getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Add to beneficiary' }).click();
    await page.getByRole('button', { name: 'Add Beneficiary' }).click();

    await page.getByRole('textbox', { name: 'Email' }).fill('beneficiary3@example.org');
    await page.getByRole('button', { name: 'Add', exact: true }).click();

    // this might be slow, sometimes -> src https://playwright.dev/docs/test-timeouts
    await expect(page.getByText('Beneficiary saved, but NO')).toBeVisible({ timeout: 10_000 });

});
