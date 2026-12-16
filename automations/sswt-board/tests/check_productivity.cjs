const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(process.env.BOARD_URL || 'http://127.0.0.1:8426/', {waitUntil:'domcontentloaded'});
    await page.getByRole('link', {name:'Productivity'}).click();
    await page.locator('#chart svg').waitFor({timeout:10000});
    const data = await (await page.request.get(new URL('api/productivity',page.url()).href)).json();
    for (const width of [1100,460,340]) {
      await page.setViewportSize({width,height:880});
      for (const unit of ['month','day','week']) {
        await page.locator('[data-unit='+unit+']').click();
        const rows = data.rows.filter(r=>r.kind===unit);
        assert.equal(await page.locator('#periods tr').count(), rows.length);
        assert.equal(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),true);
        await page.getByRole('slider').press('Home');
        assert.equal(await page.getByRole('slider').getAttribute('aria-valuenow'),'1');
        await page.getByRole('slider').press('End');
        assert.equal(await page.getByRole('slider').getAttribute('aria-valuenow'),String(rows.length));
      }
      if(process.env.PLOT_DIR) await page.screenshot({path:process.env.PLOT_DIR+'/plot'+width+'.png'});
    }
    await page.getByRole('button',{name:'Daily'}).click();
    await page.getByLabel('Steering metric').selectOption('7');
    assert.equal(await page.getByRole('button',{name:'Daily'}).isDisabled(), true);
    assert.equal(await page.locator('#reviews tr').count(), Math.max(1,data.rows.filter(r=>Object.keys(r.review).length).length));
    await page.getByLabel('Steering metric').selectOption('2');
    await page.getByLabel('Transcript source').selectOption('jake2');
    await page.getByLabel('Steering metric').selectOption('5');
    await page.getByLabel('Delivery metric').selectOption({index:3});
    await page.getByLabel('Workflow changes').uncheck();
    assert.equal(await page.locator('#annotations button').count(),0);
    await page.getByLabel('4-week trend').uncheck();
    await page.getByRole('link',{name:'sswt board'}).click();
    await page.locator('#hosts').waitFor();
    assert.deepEqual(errors,[]);
    console.log('Productivity checks passed');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
