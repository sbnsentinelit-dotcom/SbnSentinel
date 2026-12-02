const assert = require('node:assert/strict');

module.exports = async function checkClinicDirectory(browser, signIn) {
  const page = await signIn(browser, 'clinic-owner', 'dashboard');
  const navigate = () => page.getByText('Clinics & Facilities', {exact: true}).first().click();
  await navigate();
  await page.getByText('No clinics configured.').waitFor();
  assert.equal(await page.getByRole('table').count(), 1);
  const open = page.getByRole('button', {name:'Add Clinic'});
  await open.click();
  let dialog = page.getByRole('dialog');
  const fields = {'Clinic Name':'Browser QA Clinic', 'Clinic code':'BROWSER-CLINIC', 'Contact email':'clinic@example.org',
    'International phone':'+44 20 7946 0991', Address:'10 Synthetic Road', City:'London',
    'State / region':'London', 'ZIP / postal code':'SW1A 1AA'};
  for (const [name, value] of Object.entries(fields)) await dialog.getByLabel(name,{exact:true}).fill(value);
  assert.equal(await dialog.getByLabel('Time zone',{exact:true}).inputValue(),'Europe/London');
  await dialog.getByRole('checkbox',{name:/verified the postal code/i}).check();
  await dialog.getByRole('button',{name:'Create Clinic',exact:true}).click();
  await dialog.waitFor({state:'hidden'});
  const row = page.getByRole('row').filter({hasText:'BROWSER-CLINIC'});
  await row.getByText('Draft',{exact:true}).waitFor();
  await row.getByRole('button',{name:'Activate',exact:true}).click();
  await row.getByText('Active',{exact:true}).waitFor();
  await row.getByRole('button',{name:'Edit',exact:true}).click();
  dialog = page.getByRole('dialog');
  await dialog.getByLabel('City',{exact:true}).fill('Liverpool');
  await dialog.getByRole('button',{name:'Save Clinic'}).click();
  await dialog.waitFor({state:'hidden'});
  await row.getByRole('button',{name:'View',exact:true}).click();
  dialog=page.getByRole('dialog');
  await dialog.getByLabel('Eligible administrator').selectOption({label:'QA member'});
  await dialog.getByRole('button',{name:'Assign',exact:true}).click();
  await dialog.getByText('QA member',{exact:true}).waitFor();
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await page.reload(); await navigate();
  await row.getByText('Liverpool',{exact:true}).waitFor();
  await page.getByLabel('Search',{exact:true}).fill('no-such-qa-clinic');
  await page.getByText('No matching clinics.').waitFor();
  await page.getByLabel('Search',{exact:true}).fill('BROWSER-CLINIC');
  await row.getByRole('button',{name:'Deactivate'}).click();
  await row.getByText('Inactive',{exact:true}).waitFor();
  await page.getByLabel('Status', {exact: false}).selectOption('Active');
  await page.getByText('No matching clinics.').waitFor();
  await page.getByLabel('Status', {exact: false}).selectOption('Inactive');
  await row.waitFor();
  await page.getByLabel('City', {exact: true}).fill('Liverpool');
  const sorted = page.waitForResponse(response =>
    response.url().includes('/api/v1/clinics/?') && new URL(response.url()).searchParams.get('sort') === '-name');
  await page.getByLabel('Sort by').selectOption('-name');
  assert.equal((await sorted).status(), 200);
  await row.waitFor();
  const listURL = /\/api\/v1\/clinics\/\?/;
  await page.route(listURL, route => route.fulfill({
    status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'QA directory unavailable'})
  }));
  await page.getByLabel('Search', {exact: true}).fill('failure');
  await page.getByText(/QA directory unavailable/).waitFor();
  assert.equal(await row.count(), 0);
  await page.unroute(listURL);
  await page.getByLabel('Search', {exact: true}).fill('BROWSER-CLINIC');
  await row.waitFor();
  await page.context().close();
};
