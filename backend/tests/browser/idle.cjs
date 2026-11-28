const assert = require('node:assert/strict');
const { chromium } = require(process.env.AUDIT_PLAYWRIGHT || 'playwright-core');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN, headless: true });
  try {
    const pages = await Promise.all(['idle', 'active'].map(async name => {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      let polls = 0;
      page.on('response', response => {
        if (new URL(response.url()).pathname.endsWith('/notifications')) polls++;
      });
      await page.goto('http://127.0.0.1:58230', { waitUntil: 'domcontentloaded' });
      await page.locator('input[type=email]').fill(name + '@audit.example.org');
      await page.locator('input[type=password]').fill(process.env.AUDIT_PW);
      if (name === 'active') await page.getByLabel('Remember me on this device').check();
      await page.getByRole('button', { name: /Sign In to Dashboard/i }).click();
      await page.waitForURL('**/dashboard', { timeout: 90000 });
      const storage = await page.evaluate(() => [!!sessionStorage.getItem('token'), !!localStorage.getItem('token')]);
      assert.deepEqual(storage, name === 'active' ? [false, true] : [true, false]);
      return { page, polls: () => polls };
    }));
    const [idle, active] = pages;
    const bell = active.page.getByRole('button', { name: /^Notifications, / });
    await bell.click();
    const filtered = active.page.waitForResponse(r => new URL(r.url()).searchParams.get('status') === 'unread' && r.status() === 200);
    await active.page.getByLabel('Filter notifications').selectOption('unread');
    await filtered;
    await bell.click();
    const field = active.page.getByPlaceholder('Search...', { exact: true });
    await field.click({timeout: 20000});
    for (let tick = 0; tick < 7; tick++) {
      await delay(20000);
      await field.pressSequentially('check');
    }
    await idle.page.waitForURL('http://127.0.0.1:58230/', { timeout: 35000 });
    assert.equal(new URL(active.page.url()).pathname, '/dashboard');
    assert.ok(idle.polls() >= 2);
    assert.ok((await field.inputValue()).includes('check'));
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
