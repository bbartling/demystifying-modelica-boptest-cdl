/** Run after npm run build. Optionally set LAB_SCREENSHOTS to an output directory. */
import { chromium } from '@playwright/test';
import { preview } from 'vite';
import assert from 'node:assert/strict';
import path from 'node:path';

const server = await preview({ preview: { host:'127.0.0.1', port:0, open:false } });
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e=>errors.push(e.message));
  page.setDefaultTimeout(6000);
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:960});
    const capture = async name => {
      await page.evaluate(()=>document.fonts.ready);
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth), name+' overflows at '+width);
      if (process.env.LAB_SCREENSHOTS) await page.screenshot({path:path.join(process.env.LAB_SCREENSHOTS,name+'-'+width+'.png'),fullPage:true});
    };
    await page.goto(server.resolvedUrls.local[0]+'?lab=calibration');
    await page.getByText('Calibrate the house').waitFor();
    await capture('calibration');
    const plugs = page.getByRole('slider',{name:'Plug load density'});
    assert.ok(await plugs.isDisabled());
    await page.getByText('Lock plug load density').click();
    await plugs.press('End');
    assert.equal(await plugs.inputValue(), '2');
    await page.getByText('Find lowest error',{exact:false}).click();
    await page.getByRole('button',{name:'Fit plan'}).click();
    await page.getByRole('button',{name:'Interval meters'}).click();
    await page.getByText('HVAC availability · min from midnight').click();
    await page.getByLabel('Evidence for hvac availability').fill('Example fan log');
    await page.getByPlaceholder('Include units and starting value').nth(3).fill('Start at 07:00 or 07:30');
    await capture('plan');
    const download = page.waitForEvent('download');
    await page.getByText('Download plan · 1 proposed').click();
    assert.equal((await download).suggestedFilename(), 'fit-plan.json');
    await page.getByRole('button',{name:'Heat balance'}).click();
    await page.getByText('Finite difference conduction').waitFor();
    await capture('physics');
    await page.getByRole('button',{name:'Two-zone VAV'}).click();
    await page.getByText('Two-zone VAV replay').waitFor();
    await capture('vav');
    await page.getByRole('button',{name:'Select zone B'}).click();
    await page.getByText('Selected zone B').waitFor();
    await page.getByRole('slider',{name:'Replay time'}).press('Home');
    await page.getByText('00:01',{exact:true}).first().waitFor();
    await page.getByRole('button',{name:'Play',exact:true}).click();
    await page.waitForFunction(()=>Number(document.querySelector('.vav-player input').value)>1);
    await page.getByRole('button',{name:'Pause'}).click();
    console.log(width,'px passed');
  }
  assert.deepEqual(errors,[]);
} finally {
  await browser?.close();
  await server.close();
}
