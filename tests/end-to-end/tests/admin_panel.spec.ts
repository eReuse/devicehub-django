import { test, expect } from '@playwright/test';
import { login, openMenu } from './helpers';


test('Display users panel ', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Users');
  await expect(page.getByRole('heading', { name: 'List of Users' })).toBeVisible();
});


test('Create new user ', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Users');
  await page.getByRole('link', { name: 'New user' }).click();

  await page.getByRole('textbox', { name: 'Email address' }).fill('user2@example.org');
  await page.getByRole('textbox', { name: 'Password' }).fill('password');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('cell', { name: 'user2@example.org' })).toBeVisible();


});

test('Delete ADMIN user', async ({ page }) => {
  await login(page);
  await openMenu(page, 'Admin', 'Users');

  await page.getByRole('link', { name: 'user@example.org' }).click();
  await page.locator('.btn.btn-outline-danger').click();
  await expect(page.getByText('User #1 cannot be deleted')).toBeVisible();

});

test('retain ADMIN on user #1', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Users');

  await page.getByRole('link', { name: 'user@example.org' }).click();
  await page.getByRole('link', { name: 'Edit' }).click();
  await expect(page.getByText('System admin privileges will')).toBeVisible();
  await page.getByRole('checkbox', { name: 'Is admin' }).uncheck();
  await page.getByRole('button', { name: 'Save' }).click();
  await page.getByRole('link', { name: 'user@example.org' }).click();
  await page.getByRole('link', { name: 'Edit' }).click();
  await expect(page.getByRole('checkbox', { name: 'Is admin' })).toBeChecked();

});

test('Delete user', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Users');

  await page.getByRole('link', { name: 'user2@example.org' }).click();
  await page.locator('.btn.btn-outline-danger').click();
  await expect(page.getByText('This will permanently delete')).toBeVisible();
  await page.getByRole('button', { name: 'Confirm Deletion' }).click();
  await expect(page.getByRole('heading', { name: 'List of Users' })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'user2@example.org' })).toHaveCount(0);

});


test('Sort users panel ', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Users');

  await page.getByRole('link', { name: 'User ID' }).click();
  await page.getByRole('link', { name: 'User ID' }).click();
  await page.getByRole('link', { name: 'Status' }).click();
  await page.getByRole('link', { name: 'Status' }).click();
  await page.getByRole('link', { name: 'Email address' }).click();
  await page.getByRole('link', { name: 'Email address' }).click();
  await page.getByRole('link', { name: 'Last Login' }).click();
  await page.getByRole('link', { name: 'Last Login' }).click();
});


test('Lot GROUP-CRUD', async ({ page }) => {
  await login(page);

  // create lot group
  await openMenu(page, 'Admin', 'Lot Groups');
  await page.getByRole('button', { name: 'Add' }).click();
  await page.getByRole('textbox', { name: 'Tag' }).fill('Newlotgroup');
  await page.getByRole('button', { name: 'Add Lot tag' }).click();
  await expect(page.getByText('Lot Group successfully added.')).toBeVisible();

  //Edit lot group
  await page.getByRole('row', { name: 'Newlotgroup' }).getByRole('button', { name: 'Edit' }).click();
  await page.getByRole('textbox', { name: 'Tag' }).fill('NewlotgroupEdited');
  await page.getByRole('button', { name: 'Save Changes' }).click();
  await expect(page.getByText('Lot Group updated')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'NewlotgroupEdited' })).toBeVisible();

  //Delete lot group
  await page.getByRole('row', { name: 'NewlotgroupEdited' }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('Are you sure you want to delete this lot group? NewlotgroupEdited')).toBeVisible();
  await page.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(page.getByText('Lot Group has been deleted.')).toBeVisible();


});

test('Lot group already exists (Inbox)', async ({ page }) => {
  await login(page);

  await openMenu(page, 'Admin', 'Lot Groups');

  await page.getByRole('button', { name: 'Add' }).click();
  await page.getByRole('textbox', { name: 'Tag' }).fill('Newgroup');
  await page.getByRole('button', { name: 'Add Lot tag' }).click();

  await page.getByRole('button', { name: 'Add' }).click();
  await page.getByRole('textbox', { name: 'Tag' }).fill('Newgroup');
  await page.getByRole('button', { name: 'Add Lot tag' }).click();
  await expect(page.getByText('The name \'Newgroup\' exist.')).toBeVisible();
});
