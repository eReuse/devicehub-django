## Quickstart

This section runs [end-to-end tests](https://en.wikipedia.org/wiki/System_testing) using [playwright](https://playwright.dev)

Install playwright with `npm ci` and `npx playwright install firefox`, then run all the tests with `./run.sh`. It uses the URL in `.env` (see `.env.example`), and it needs a docker deployment (`./docker-reset.sh`) with demo data.

The tests change the data, so run them on a **fresh** deployment (never on one with real data), and reset it before running them again.

`headed= ./run.sh` runs them without opening the browser, and `project=chromium ./run.sh` uses another browser.

## Developer 

When introducing a new test, use `.only` temporarily to just enable that test

```js
test.only('NEW example', async ({ page }) => {
    await login(page);
    test.setTimeout(0)
    await page.pause();
});
```

Put common steps (login, menu, lots) in `tests/helpers.ts`, and do not copy into the selectors the icons that `playwright codegen` records: they break the test when the icon changes.
