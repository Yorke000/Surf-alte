// tools/og_boards.py が作った HTML を撮影して PNG にする
const { chromium } = require('playwright');
const jobs = require('./.og_build/jobs.json');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  for (const [src, dst] of jobs) { await p.goto('file://' + src); await p.screenshot({ path: dst }); }
  await b.close();
})();
