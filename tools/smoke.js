#!/usr/bin/env node
// Klick-Test der Seite mit Playwright (nur lokal, nicht im Repo installiert, nicht in CI).
// Aufruf: python3 -m http.server 8765 & node tools/smoke.js [http://localhost:8765/]
// Prüft: Konsole fehlerfrei, alle Menüpunkte, Zurück-Button, Filter, Karten zu/auf, Anker, 360 px ohne Querscrollen.
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8765/';
const fail = [];
const ok = (cond, text) => {
  if (!cond) fail.push(text);
};

(async () => {
  const browser = await chromium.launch();
  for (const [w, h] of [
    [1280, 900],
    [360, 800]
  ]) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    const errs = [];
    page.on('console', m => m.type() === 'error' && errs.push(m.text()));
    page.on('pageerror', e => errs.push(String(e)));
    await page.goto(BASE + '#termine');
    await page.waitForSelector('#artists .ab');
    const tag = `${w}px`;

    // Menü: jede Unterseite sichtbar, die anderen versteckt
    for (const v of ['tipps', 'portale', 'quellen', 'neu', 'termine']) {
      await page.click(`#menu a[href="#${v}"]`);
      await page.waitForFunction(x => location.hash === '#' + x, v);
      await page.waitForTimeout(100);
      ok(await page.isVisible(`[data-view="${v}"]`), `${tag}: #${v} nicht sichtbar`);
    }
    await page.goBack();
    ok(page.url().endsWith('#neu'), `${tag}: Zurück-Button führt nicht zu #neu`);

    // Filter: Künstler, Land, Stufe, zurücksetzen
    await page.goto(BASE + '#termine');
    await page.waitForSelector('#artists .ab');
    const n0 = await page.textContent('#n');
    await page.click('#artists .ab[data-a="maluma"]');
    await page.waitForTimeout(200);
    ok((await page.getAttribute('#artists .ab[data-a="maluma"]', 'aria-pressed')) === 'true', `${tag}: Künstlerfilter`);
    for (const sel of ['#land', '#status']) {
      const opts = await page.$$eval(`${sel} option`, o => o.map(x => x.value));
      if (opts[1] !== undefined) await page.selectOption(sel, opts[1]);
      await page.waitForTimeout(300); // Neuzeichnen (View Transition) abwarten
    }
    await page.goto(BASE + '#termine');
    ok(await page.isVisible('#n'), `${tag}: Zähler fehlt (Start ${n0})`);

    // Karten auf Tipps/Quellen zugeklappt, Anker öffnet die Karte; Portale zugeklappt
    await page.goto(BASE + '#tipps');
    ok((await page.locator('#tipps-list details.sd[open]').count()) === 0, `${tag}: Tipps-Karten nicht zugeklappt`);
    await page.goto(BASE + '#q-maluma');
    await page.waitForTimeout(300);
    ok(await page.$eval('#q-maluma details.sd', d => d.open), `${tag}: #q-maluma öffnet die Karte nicht`);
    await page.goto(BASE + '#portale');
    ok((await page.locator('#portale-list details').count()) > 0, `${tag}: keine Ticketportale`);
    ok((await page.locator('#portale-list details[open]').count()) === 0, `${tag}: Portale nicht zugeklappt`);

    // Kein Querscrollen, Konsole sauber
    ok((await page.evaluate(() => document.documentElement.scrollWidth)) <= w, `${tag}: Seite breiter als ${w}px`);
    ok(errs.length === 0, `${tag}: Konsole: ${errs.join(' | ')}`);
    await page.close();
  }
  await browser.close();
  if (fail.length) {
    console.log('FEHLER\n' + fail.join('\n'));
    process.exit(1);
  }
  console.log('Klick-Test bestanden.');
})();
