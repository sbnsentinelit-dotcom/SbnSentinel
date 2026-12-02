// Use the mounted UI and API against the disposable database started by run_ms003.py.
const assert = require('node:assert/strict');
const { chromium } = require(process.env.AUDIT_PLAYWRIGHT || 'playwright-core');

async function signIn(browser, email, landing) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 880 } });
  const page = await context.newPage();
  await page.goto('http://127.0.0.1:58230', { waitUntil: 'domcontentloaded' });
  await page.locator('input[type=email]').fill(email + '@audit.example.org');
  await page.locator('input[type=password]').fill(process.env.AUDIT_PW);
  await page.getByRole('button', { name: /sign in to dashboard/i }).click();
  await page.waitForURL('**/' + landing, { timeout: 90000 });
  return page;
}

async function directory(browser) {
  const page = await signIn(browser, 'platform', 'super-admin');
  await page.getByRole('button', { name: /Clinics \(Tenants\)/ }).click();
  return page;
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN, headless: true });
  try {
    await require('./ms004.cjs')(browser, signIn);
    const page = await directory(browser);
    await page.getByRole('button', { name: /Add organization/i }).click();
    const dialog = page.getByRole('dialog', { name: 'Organization profile' });
    const fields = { 'Organization name': 'Harbor Browser QA', 'Legal name': 'Harbor QA Limited',
      'Display name': 'Harbor', 'Organization code': 'HARBOR-BROWSER', 'Contact person': 'QA Contact',
      'Contact email': 'qa@example.org', 'International phone': '2025550123', Address: '10 Example Street' };
    for (const [label, value] of Object.entries(fields)) await dialog.getByLabel(label, {exact:true}).fill(value);
    await dialog.getByLabel('Country', {exact:true}).selectOption('US');
    await dialog.getByLabel('Time zone', {exact:true}).selectOption('America/New_York');
    await dialog.getByLabel('Status', {exact:true}).selectOption('Active');
    await dialog.getByRole('button', { name: 'Create organization' }).click();
    await dialog.getByText(/Enter \+ followed by the country code/).waitFor();
    await dialog.getByLabel('International phone').fill('+1 202 555 0123');
    await dialog.getByRole('alert').waitFor({state: 'hidden'});
    const createdResponse = page.waitForResponse(res => res.url().endsWith('/api/v1/organizations') && res.request().method() === 'POST');
    await dialog.getByRole('button', { name: 'Create organization' }).click();
    const created = await createdResponse;
    assert.equal(created.status(), 201);
    const { id } = await created.json();
    assert.ok(id);
    const second = await directory(browser);
    await second.getByRole('button', { name: 'Edit Harbor Browser QA' }).click();
    const detail = second.getByRole('dialog');
    assert.equal(await detail.getByLabel('Organization code').inputValue(), 'HARBOR-BROWSER');
    assert.equal(await detail.getByLabel('International phone').inputValue(), '+12025550123');
    assert.ok(await detail.getByLabel('Organization code').isDisabled());
    await detail.getByLabel('Organization name', {exact:true}).fill('Harbor Browser Updated');
    await detail.getByLabel('Time zone', {exact:true}).selectOption('America/Chicago');
    await detail.getByLabel('International phone').fill('+1 312-555-0142');
    const patchResponse = second.waitForResponse(res => res.url().endsWith('/organizations/' + id) && res.request().method() === 'PATCH');
    await detail.getByRole('button', {name:'Save organization'}).click();
    assert.equal((await patchResponse).status(), 200);
    await page.reload();
    await page.getByRole('button', { name: /Clinics \(Tenants\)/ }).click();
    await page.getByLabel('Search organizations').fill('HARBOR-BROWSER');
    await page.getByRole('button', { name: 'Edit Harbor Browser Updated' }).click();
    assert.equal(await page.getByRole('dialog').getByLabel('Time zone', {exact:true}).inputValue(), 'America/Chicago');
    assert.equal(await page.getByRole('dialog').getByLabel('International phone').inputValue(), '+13125550142');
    const preferences = page.getByRole('dialog');
    await preferences.getByLabel('Date format').selectOption('DD/MM/YYYY');
    const saving = page.waitForResponse(res => res.url().endsWith('/preferences') && res.request().method() === 'PUT');
    await preferences.getByRole('button', {name:'Save preferences'}).click();
    assert.equal((await saving).status(), 200);
    // The second session opened the form before the first changed the date format.
    await detail.getByLabel('Time format').selectOption('12h');
    const secondSave = second.waitForResponse(res => res.url().endsWith('/preferences') && res.request().method() === 'PUT');
    await detail.getByRole('button', {name:'Save preferences'}).click();
    assert.equal((await secondSave).status(), 200);
    await detail.getByLabel('Date format').locator('option:checked').filter({hasText:'DD/MM/YYYY'}).waitFor({state:'attached'});

    // A stale edit to the same field must fail without resetting the other session's change.
    await detail.getByLabel('Date format').selectOption('MM/DD/YYYY');
    const editDate = second.waitForResponse(res => res.url().endsWith('/preferences') && res.request().method() === 'PUT');
    await detail.getByRole('button', {name:'Save preferences'}).click();
    assert.equal((await editDate).status(), 200);
    await preferences.getByLabel('Date format').selectOption('YYYY-MM-DD');
    const staleSave = page.waitForResponse(res => res.url().endsWith('/preferences') && res.request().method() === 'PUT');
    await preferences.getByRole('button', {name:'Save preferences'}).click();
    assert.equal((await staleSave).status(), 409);
    await preferences.getByRole('alert').filter({hasText:'Another administrator changed'}).waitFor();
    await page.setViewportSize({width: 390, height: 700});
    await preferences.evaluate(el => { el.scrollTop = el.scrollHeight; });
    const close = preferences.getByRole('button', {name:'Close',exact:true});
    const dialogBox = await preferences.boundingBox();
    const closeBox = await close.boundingBox();
    assert.ok(await preferences.evaluate(el => el.scrollTop > 0));
    assert.ok(closeBox && dialogBox && closeBox.y >= dialogBox.y && closeBox.y < dialogBox.y + 60 &&
      closeBox.x > dialogBox.x + dialogBox.width / 2, 'close should remain in the top right when scrolled');
    await close.click();
    await preferences.waitFor({state:'hidden'});
    await page.setViewportSize({width:1280,height:880});
    for (const [label, path] of [['Suspend','suspend'], ['Archive','archive'], ['Restore','restore']]) {
      const saved = page.waitForResponse(res => res.url().endsWith('/organizations/' + id + '/' + path));
      if (path === 'archive') page.once('dialog', dialog => dialog.accept());
      await page.getByRole('row').filter({hasText:'Harbor Browser Updated'}).getByRole('button', {name:label,exact:true}).click();
      if (path === 'restore') {
        const restore = page.getByRole('dialog', {name:'Restore organization'});
        await restore.getByLabel('Reason').fill('QA contract renewed');
        await restore.getByRole('button', {name:'Restore',exact:true}).click();
      }
      assert.equal((await saved).status(), 200, path);
    }
    await second.reload();
    await second.getByRole('button', {name:/Clinics \(Tenants\)/}).click();
    const row = second.getByRole('row').filter({hasText:'Harbor Browser Updated'});
    await row.getByText('Suspended', {exact:true}).waitFor();
    await row.getByRole('button', {name:'Edit Harbor Browser Updated'}).click();
    const persisted = second.getByRole('dialog');
    assert.equal(await persisted.getByLabel('Date format').inputValue(), 'MM/DD/YYYY');
    assert.equal(await persisted.getByLabel('Time format').inputValue(), '12h');
    for (const name of ['owner', 'reviewer']) {
      const archived = await signIn(browser, name, 'dashboard');
      await archived.getByRole('heading', {name:'Archived Browser Fixture'}).waitFor();
      await archived.getByRole('heading', {name:'System Audit Logs'}).waitFor();
      await archived.getByText('Archived · Read-only').waitFor();
      assert.equal(await archived.getByText('Harbor Browser Updated', {exact:true}).count(), 0);
      assert.equal(await archived.getByRole('button', {name:/Save organization|Patient Flow/}).count(), 0);
    }
    console.log('Both archived review roles opened their own read-only history.');
    console.log('Two independent sessions verified organization registration, edits, preferences and lifecycle after reload.');
  } finally { await browser.close(); }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
