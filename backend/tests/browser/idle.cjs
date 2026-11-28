// MS-001 / PR #8 re-audit A2, in Chromium against a production build, for one idle policy (IDLE_MINUTES):
//   idle      dashboard nobody touches                 -> back to sign-in on its own
//   active    dashboard where someone types every 9 s  -> stays signed in
//   slow      the same, with every API answer delayed 3 s (delayed polls and reports) -> stays signed in
//   platform  Platform Admin overview nobody touches   -> cleared and back to sign-in, no click needed
const assert = require('node:assert/strict');
const { chromium } = require(process.env.AUDIT_PLAYWRIGHT || 'playwright-core');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const APP = 'http://127.0.0.1:58230';
const IDLE_MS = Number(process.env.IDLE_MINUTES || 2) * 60_000;

async function signIn(browser, name, landing) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  let polls = 0;
  page.on('response', response => {
    if (new URL(response.url()).pathname.endsWith('/notifications')) polls++;
  });
  if (name === 'slow') {
    await page.route('**/api/v1/**', async route => { await delay(3000); await route.continue(); });
  }
  await page.goto(APP, { waitUntil: 'domcontentloaded' });
  await page.locator('input[type=email]').fill(name + '@audit.example.org');
  await page.locator('input[type=password]').fill(process.env.AUDIT_PW);
  if (name === 'active') await page.getByLabel('Remember me on this device').check();
  await page.getByRole('button', { name: /Sign In to Dashboard/i }).click();
  await page.waitForURL('**/' + landing, { timeout: 90000 });
  if (name === 'idle' || name === 'active') {
    const storage = await page.evaluate(() => [!!sessionStorage.getItem('token'), !!localStorage.getItem('token')]);
    assert.deepEqual(storage, name === 'active' ? [false, true] : [true, false]);
  }
  return { page, polls: () => polls, at: Date.now() };
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN, headless: true });
  try {
    const [idle, active, slow, platform] = await Promise.all([
      signIn(browser, 'idle', 'dashboard'), signIn(browser, 'active', 'dashboard'),
      signIn(browser, 'slow', 'dashboard'), signIn(browser, 'platform', 'super-admin'),
    ]);
    const started = Date.now();
    await platform.page.getByText('Active Users').first().waitFor({ timeout: 30000 });

    const bell = active.page.getByRole('button', { name: /^Notifications, / });
    await bell.click();
    const filtered = active.page.waitForResponse(r => new URL(r.url()).searchParams.get('status') === 'unread' && r.status() === 200);
    await active.page.getByLabel('Filter notifications').selectOption('unread');
    await filtered;
    await bell.click();
    const fields = await Promise.all([active, slow].map(async who => {
      const field = who.page.getByPlaceholder('Search...', { exact: true });
      await field.click({ timeout: 20000 });
      return field;
    }));

    // Groups of keystrokes about nine seconds apart for longer than the limit plus the time it takes the
    // untouched screens to notice it.
    const typingUntil = started + IDLE_MS + 40_000;
    const gone = { idle: null, platform: null };
    while (Date.now() < typingUntil) {
      await delay(9000);
      await Promise.all(fields.map(field => field.pressSequentially('check')));
      for (const [name, who] of [['idle', idle], ['platform', platform]]) {
        if (gone[name] === null && new URL(who.page.url()).pathname === '/') gone[name] = Date.now() - who.at;
      }
    }
    for (const [name, who] of [['idle', idle], ['platform', platform]]) {
      if (gone[name] === null) {
        await who.page.waitForURL(APP + '/', { timeout: 30000 });
        gone[name] = Date.now() - who.at;
      }
    }
    // Not before the limit, and within half a minute after it (measured from each screen's own sign-in).
    for (const name of ['idle', 'platform']) {
      assert.ok(gone[name] >= IDLE_MS - 3000, name + ' signed out too early: ' + gone[name]);
      assert.ok(gone[name] <= IDLE_MS + 30000, name + ' signed out too late: ' + gone[name]);
    }
    // The untouched Platform Admin page cleared itself: sign-in screen, no protected data, no stored token.
    assert.equal(await platform.page.getByText('Active Users').count(), 0);
    assert.equal(await platform.page.evaluate(() => !!(sessionStorage.getItem('token') || localStorage.getItem('token'))), false);
    for (const [who, field] of [[active, fields[0]], [slow, fields[1]]]) {
      assert.equal(new URL(who.page.url()).pathname, '/dashboard');
      assert.ok((await field.inputValue()).includes('check'));
    }
    assert.ok(idle.polls() >= 1);
    console.log(JSON.stringify({ idle_minutes: IDLE_MS / 60000, idle_signed_out_after_ms: gone.idle,
      platform_signed_out_after_ms: gone.platform }));
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
