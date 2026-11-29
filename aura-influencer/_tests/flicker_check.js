const { chromium } = require('playwright');
(async () => {
  const port = process.argv[2];
  const b = await chromium.launch(); const pg = await b.newPage({ viewport: { width: 1200, height: 900 } });
  const errs = []; pg.on('pageerror', e => errs.push(e.message));
  await pg.goto('http://127.0.0.1:' + port + '/'); await pg.waitForTimeout(1500);
  await pg.evaluate(() => { window.__mut = 0; window.__main = 0; new MutationObserver(r => { window.__mut += r.length; }).observe(document.getElementById("dp_chat"), {childList: true, subtree: true}); new MutationObserver(r => { window.__main += r.length; }).observe(document.getElementById('dp_main'), {childList: true}); });
  await pg.waitForTimeout(6000);
  const res = await pg.evaluate(() => ({chatMut: window.__mut, mainMut: window.__main, logs: document.querySelectorAll('#dpa_log').length, hasChat: !!document.getElementById('dpa_in')}));
  console.log(JSON.stringify({res, errs})); await b.close();
})();
