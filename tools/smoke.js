#!/usr/bin/env node
// Klick-Test der Seite mit Playwright (nur lokal, nicht im Repo installiert, nicht in CI).
// Aufruf: python3 -m http.server 8765 & node tools/smoke.js [http://localhost:8765/]
// Prüft: Konsole fehlerfrei, alle Menüpunkte, Zurück-Button, Filter, Karten zu/auf, Anker, 360 px ohne Querscrollen, Absagen.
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

    // Termine ohne Datum: eine Zeile, per Tastatur aufklappbar, mit Quellen
    const offen = page.locator('#list details.od');
    if (await offen.count()) {
      const erste = offen.first();
      ok(!(await erste.locator('.od-b').isVisible()), `${tag}: Termin ohne Datum nicht zugeklappt`);
      await erste.locator('summary').focus();
      await page.keyboard.press('Enter');
      ok(await erste.locator('.od-b .links').last().isVisible(), `${tag}: Quellen klappen nicht auf`);
      ok(
        (await page.evaluate(() => document.documentElement.scrollWidth)) <= w,
        `${tag}: aufgeklappter Termin breiter als ${w}px`
      );
    }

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

  // Abgesagte Konzerte: kein Vorverkaufs-Hinweis und kein Kalendereintrag (eigene Testdaten statt data/termine.json)
  const tag = n => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const abend = (stadt, tage, status) => ({
    kuenstler: 'maluma',
    stadt,
    land: 'Deutschland',
    halle: 'Testhalle',
    status,
    datum_iso: tag(tage),
    seit: '2026-12-01',
    belege: ['b'],
    verkauf: [{ art: 'Presale', start: tag(5) + 'T10:00' }]
  });
  const termine = [abend('Absagestadt', 90, 'abg'), abend('Köln', 100, 'best'), abend('Köln', 101, 'abg')];
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.route('**/data/termine.json', r =>
    r.fulfill({ json: { belege: { b: { name: 'Test', url: 'https://example.org/' } }, termine } })
  );
  await page.goto(BASE + '#termine');
  await page.waitForSelector('#list .ev');
  const soon = await page.textContent('#soon');
  ok(soon.includes('Köln'), 'Absage: Vorverkauf des Konzerts, das stattfindet, fehlt');
  ok(!soon.includes('Absagestadt'), 'Absage: „Bald im Vorverkauf“ nennt ein abgesagtes Konzert');
  ok(!(await page.textContent('#lead')).includes('Absagestadt'), 'Absage: Kopfzeile nennt abgesagten Vorverkauf');
  const abgesagt = page.locator('.ev', { hasText: 'Absagestadt' });
  ok((await abgesagt.locator('.sale').count()) === 0, 'Absage: Zeile nennt noch einen Verkaufsstart');
  ok((await abgesagt.locator('[data-ics]').count()) === 0, 'Absage: Kalender-Knopf bei abgesagtem Konzert');
  const [datei] = await Promise.all([
    page.waitForEvent('download'),
    page.locator('.ev', { hasText: 'Köln' }).locator('[data-ics]').click()
  ]);
  const ics = require('fs').readFileSync(await datei.path(), 'utf8');
  const tage = [...ics.matchAll(/DTSTART;VALUE=DATE:(\d+)/g)].map(m => m[1]).join();
  ok(tage === tag(100).replace(/-/g, ''), `Absage: Kalenderdatei enthält die Tage ${tage}`);

  await browser.close();
  if (fail.length) {
    console.log('FEHLER\n' + fail.join('\n'));
    process.exit(1);
  }
  console.log('Klick-Test bestanden.');
})();
