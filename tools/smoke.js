#!/usr/bin/env node
// Klick-Test der Seite mit Playwright (nur lokal, nicht im Repo installiert, nicht in CI).
// Aufruf: python3 -m http.server 8765 & node tools/smoke.js [http://localhost:8765/]
// Prüft: Konsole fehlerfrei, alle Menüpunkte, Zurück-Button, Filter, Karten zu/auf, Anker, 360 px ohne Querscrollen, Absagen,
// Laden ohne Sprung, Ladefehler, große Schrift, Weg vom Ticket zum Termin.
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

  // Laden: Platz ist schon reserviert, der Inhalt springt nicht, und bis dahin steht kein erfundenes Datum da
  for (const [w, h] of [
    [1280, 800],
    [390, 844]
  ]) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    await page.addInitScript(() => {
      window.sprung = 0;
      new PerformanceObserver(l => l.getEntries().forEach(e => e.hadRecentInput || (window.sprung += e.value))).observe(
        { type: 'layout-shift', buffered: true }
      );
    });
    let frei;
    const warten = new Promise(r => (frei = r));
    await page.route('**/data/*.json', async r => (await warten, r.continue()));
    await page.goto(BASE);
    await page.waitForTimeout(300);
    ok((await page.textContent('#list')).includes('werden geladen'), `${w}px: kein Ladehinweis`);
    ok(!/\d{4}/.test(await page.textContent('.stand')), `${w}px: festes Prüfdatum vor dem Laden`);
    ok(await page.isDisabled('#land'), `${w}px: Auswahlfeld vor dem Laden bedienbar`);
    frei();
    await page.waitForSelector('#list .ev');
    await page.waitForTimeout(500);
    const cls = await page.evaluate(() => window.sprung);
    ok(cls <= 0.1, `${w}px: Seite springt beim Laden (${cls.toFixed(2)})`);
    ok(await page.isEnabled('#land'), `${w}px: Auswahlfeld bleibt gesperrt`);

    // Menü: am Desktop immer sichtbar, Logo und „Termine“ führen ganz nach oben
    for (const sel of ['.brand', '#menu a[href="#termine"]']) {
      await page.evaluate(() => scrollTo(0, 1200));
      const oben = await page.$eval('.nav', n => n.getBoundingClientRect().top);
      if (w > 700) ok(oben === 0, `${w}px: Menü scrollt weg (${oben})`);
      await page.$eval(sel, a => a.click());
      await page.waitForTimeout(200);
      ok((await page.evaluate(() => scrollY)) === 0, `${w}px: ${sel} führt nicht nach oben`);
    }
    await page.goto('about:blank');
    await page.goto(BASE + '#termine');
    await page.waitForSelector('#list .ev');
    await page.waitForTimeout(300);
    ok((await page.evaluate(() => scrollY)) === 0, `${w}px: #termine startet nicht oben`);

    // Gewählter Künstler ist nach dem Neuladen in der Leiste zu sehen
    await page.click('#artists .ab:last-child');
    await page.waitForTimeout(500);
    await page.reload();
    await page.waitForSelector('#list .empty, #list .ev');
    const b = await page.$eval('#artists .ab[aria-pressed="true"]', e => e.getBoundingClientRect().toJSON());
    ok(b.left >= 0 && b.right <= w, `${w}px: gewählter Künstler nicht sichtbar (x = ${Math.round(b.left)})`);
    await page.close();
  }

  // Große Schrift am Handy: Städtenamen bleiben ganz, kein Querscrollen
  {
    const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
    await page.goto(BASE);
    await page.waitForSelector('#list .od');
    const r = await page.evaluate(() => {
      const alle = [...document.querySelectorAll('body *')].map(e => [e, parseFloat(getComputedStyle(e).fontSize)]);
      alle.forEach(([e, g]) => (e.style.fontSize = g * 2 + 'px'));
      const zeilen = e => {
        const x = document.createRange();
        x.selectNodeContents(e);
        return new Set([...x.getClientRects()].map(c => Math.round(c.top))).size;
      };
      return {
        zerbrochen: [...document.querySelectorAll('.od > summary .c')]
          .filter(c => !/[\s-]/.test(c.textContent) && zeilen(c) > 1)
          .map(c => c.textContent),
        breite: document.documentElement.scrollWidth
      };
    });
    ok(!r.zerbrochen.length, `200 % Schrift: Namen zerbrochen: ${r.zerbrochen.join(', ')}`);
    ok(r.breite <= 360, `200 % Schrift: Seite ${r.breite}px breit`);
    await page.close();
  }

  // Terminliste nicht ladbar: ehrliche Überschrift, keine Nullen, Knopf zum Neuladen
  {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.route('**/data/termine.json', r => r.abort());
    await page.goto(BASE);
    await page.waitForSelector('#warn .empty');
    const text = await page.innerText('body');
    ok(text.includes('Termine konnten nicht geladen werden'), 'Ladefehler: Überschrift sagt es nicht');
    ok(!/keiner deiner|0 Termine|Keine Termine/.test(text), 'Ladefehler: Seite behauptet, es gebe keine Termine');
    await page.unroute('**/data/termine.json');
    await page.click('[data-reload]', { timeout: 3000 }).catch(() => fail.push('Ladefehler: kein Knopf „Neu laden“'));
    await page
      .waitForSelector('#list .ev', { timeout: 5000 })
      .catch(() => fail.push('Ladefehler: Neu laden hilft nicht'));
    await page.close();
  }

  // Kleinigkeiten der Bedienung: Sprunglink, Namen ohne Termine, aufgeklappte Zeilen, ruhige Filterzeile
  {
    const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
    await page.goto(BASE);
    await page.waitForSelector('#list .od');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    ok(await page.evaluate(() => document.activeElement.id === 'list'), 'Sprunglink führt nicht zur Terminliste');

    const hoehe = () => page.$eval('#artists-bar', e => e.offsetHeight);
    const vorher = await hoehe();
    await page.locator('#list .od > summary').first().click();
    await page.selectOption('#land', 'Deutschland');
    await page.waitForTimeout(500);
    ok((await page.locator('#list .od[open]').count()) === 1, 'Aufgeklappte Zeile schließt sich beim Filtern');
    ok((await hoehe()) === vorher, `Filterleiste springt beim Filtern (${vorher} auf ${await hoehe()}px)`);
    await page.click('#reset');
    await page.waitForTimeout(500);

    const ohne = page.locator('#list .none button').first();
    if (await ohne.count()) {
      const name = await ohne.innerText();
      await ohne.click();
      await page.waitForTimeout(500);
      const kasten = page.locator('#list .empty');
      ok((await kasten.innerText()).includes(name), 'Name ohne Termine: Filter greift nicht');
      const y = await kasten.evaluate(e => e.getBoundingClientRect().top);
      ok(y >= 0 && y < 400, `Name ohne Termine: Kasten nicht im Bild (y = ${y})`);
    } else fail.push('Name ohne Termine ist kein Knopf');
    ok(
      await page.$$eval('a[target="_blank"]', l => l.every(a => a.textContent.includes('neuer Tab'))),
      'Link in neuen Tab sagt es Screenreadern nicht'
    );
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
  await page.selectOption('#status', 'abg');
  await page.waitForTimeout(500);
  ok((await page.textContent('#soon')) === '', '„Bald im Vorverkauf“ beachtet den Filter nicht');
  await page.selectOption('#status', '');
  await page.waitForTimeout(500);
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

  // Zwei Abende: je Abend ein Kalendereintrag, und der Knopf für alle sagt, wie viele es sind.
  // Das Ticket führt zum Termin, auch wenn ein Filter ihn gerade ausblendet
  const zwei = [
    { ...abend('Köln', 100, 'ausv'), verkauf: [] },
    { ...abend('Köln', 101, 'vvk'), verkauf: [], tickets: [{ name: 'Halle', url: 'https://example.org/t' }] },
    { ...abend('Wien', 120, 'ang'), land: 'Österreich', verkauf: [] }
  ];
  const p2 = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await p2.route('**/data/termine.json', r =>
    r.fulfill({ json: { belege: { b: { name: 'Test', url: 'https://example.org/' } }, termine: zwei } })
  );
  await p2.goto(BASE);
  await p2.waitForSelector('#list .ev');
  const koeln = p2.locator('.ev', { hasText: 'Köln' });
  ok(
    (await koeln.locator('.links [data-ics]').innerText()).includes('Beide Abende'),
    'Kalender: Knopf nennt die Zahl nicht'
  );
  const einzeln = koeln.locator('.dates [data-ics]');
  ok((await einzeln.count()) === 2, 'Kalender: kein Knopf je Abend');
  if ((await einzeln.count()) === 2) {
    const [d] = await Promise.all([p2.waitForEvent('download'), einzeln.last().click()]);
    const t = [
      ...require('fs')
        .readFileSync(await d.path(), 'utf8')
        .matchAll(/DTSTART;VALUE=DATE:(\d+)/g)
    ];
    ok(t.map(m => m[1]).join() === tag(101).replace(/-/g, ''), `Kalender: Abend einzeln enthält ${t.map(m => m[1])}`);
  }
  await p2.selectOption('#land', 'Österreich');
  await p2.waitForTimeout(500);
  if (await p2.isVisible('#tk-go')) {
    await p2.click('#tk-go');
    await p2.waitForTimeout(500);
    ok(await koeln.isVisible(), 'Ticket: Termin bleibt ausgeblendet');
    const y = await koeln.evaluate(e => e.getBoundingClientRect().top).catch(() => -1);
    ok(y >= 0 && y < 400, `Ticket: führt nicht zum Termin (y = ${y})`);
  } else fail.push('Ticket: kein Weg zu den Karten');

  await browser.close();
  if (fail.length) {
    console.log('FEHLER\n' + fail.join('\n'));
    process.exit(1);
  }
  console.log('Klick-Test bestanden.');
})();
