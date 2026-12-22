import { test, expect } from '@playwright/test';
import { TEST_SITE, TEST_USER, fillLogin, login } from './helpers';

test('Login success', async ({ page }) => {
    await login(page);

    //checks that ui is now logged in
    await expect(page.getByRole('link', { name: 'Evidences' })).toBeVisible();
});

test('Login failed', async ({ page }) => {
    await fillLogin(page, TEST_USER, 'incorrect password');
    await expect(page.getByText('Login error. Check')).toBeVisible();
});

test('Recover Password', async ({ page }) => {
    await page.goto(TEST_SITE);

    await page.getByRole('link', { name: 'Forgot your password?' }).click();
    await page.getByPlaceholder('Email').fill(TEST_USER);
    await page.getByRole('button', { name: 'Reset Password' }).click();
    await expect(page.getByRole('heading', { name: 'Password reset sent' })).toBeVisible();
    await page.getByRole('link', { name: 'Back to login' }).click();
    await expect(page.getByPlaceholder('Email address')).toBeVisible();
});
