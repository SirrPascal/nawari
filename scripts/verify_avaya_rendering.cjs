// Run against the loopback-only development Grafana with the portal's Playwright installation.
const { chromium } = require('../network observability/platform/web/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const { performance } = require('node:perf_hooks');

async function run() {
  const base = new URL(process.env.GRAFANA_URL);
  if (base.hostname !== '127.0.0.1') throw Error('Expected local development Grafana');
  const output = process.argv[2];
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH});
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('console', m => { if (/failed to preload plugin/i.test(m.text())) errors.push(m.text().split('\n')[0]); });
    await page.goto(new URL('/login', base).href);
    await page.locator('[name=user]').fill('admin');
    await page.locator('[name=password]').fill(process.env.GRAFANA_PASSWORD);
    await page.locator('[type=submit]').click();
    await page.waitForURL(u => u.pathname !== '/login');
    const root = path.resolve(__dirname, '../docker/grafana/dashboards');
    const results = [];
    for (const folder of ['voice_and_communications', 'servers_and_applications']) {
      for (const file of fs.readdirSync(path.join(root, folder)).filter(f => f.endsWith('.json'))) {
        const dashboard = JSON.parse(fs.readFileSync(path.join(root, folder, file)));
        const panel = dashboard.panels.find(p => !['row','text'].includes(p.type));
        for (const theme of ['dark','light']) {
          for (const [width,height] of [[1280,800],[1440,900],[1920,1080],[2560,1440]]) {
            await page.setViewportSize({width,height});
            const start = performance.now();
            await page.goto(new URL('/d/'+dashboard.uid+'/view?theme='+theme+'&from=now-24h&to=now', base).href);
            await page.getByText(panel.title,{exact:true}).first().waitFor({state:'visible'});
            const titleVisibleMs = Math.round(performance.now()-start);
            await page.screenshot({path:path.join(output, dashboard.uid+'-'+theme+'-'+width+'.png')});
            results.push({uid:dashboard.uid,theme,width,height,titleVisibleMs,panelTitle:panel.title});
          }
        }
        console.log(dashboard.uid, results.length);
      }
    }
    fs.writeFileSync(path.join(output,'results.json'), JSON.stringify({results,errors},null,2));
    if (errors.length || results.length !== 72) throw Error('Rendering acceptance failed');
  } finally { await browser.close(); }
}
run().catch(e => { console.error(e.message); process.exitCode=1; });
