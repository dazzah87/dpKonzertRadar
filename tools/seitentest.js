// Läuft in der Seite selbst, geladen von tools/browsertest.py (nur im Test, nie auf der veröffentlichten Seite).
// Vergleicht die Seite mit den Daten: Kein Termin darf still fehlen, weder in der Liste noch im Filter noch im Kalender.
// Schickt am Ende die Liste der Fehler an den Testserver.
'use strict';
(async () => {
  const fehler = [];
  const ok = (bedingung, text) => bedingung || fehler.push(text);
  const $ = i => document.getElementById(i);
  const alle = (wahl, in_ = document) => [...in_.querySelectorAll(wahl)];
  const kurz = () => new Promise(r => setTimeout(r, 60));
  const lade = name => fetch('data/' + name).then(r => r.json());
  // Eigene Berechnung statt der Funktionen aus app.js, sonst prüfte der Code sich selbst
  const heute = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
  const tag = t => t.datum_bis || t.datum_iso || '';
  // Eine Absage ohne Datum verschwindet nach 30 Tagen
  const alteAbsage = t =>
    t.status === 'abg' && !!t.geaendert && Date.parse(heute) - Date.parse(t.geaendert) > 30 * 864e5;
  const vorbei = t => (tag(t) ? tag(t) < heute : alteAbsage(t));
  const OSTEN = ['Finnland', 'Griechenland', 'Rumänien', 'Bulgarien', 'Estland', 'Lettland', 'Litauen', 'Zypern'];
  const zoneVon = land =>
    ({ Großbritannien: 'London', Portugal: 'Lisbon', Irland: 'Dublin' })[land] ||
    (OSTEN.includes(land) ? 'Helsinki' : 'Berlin');
  const wo = t => `${t.kuenstler}, ${t.stadt}, ${t.datum_iso || 'ohne Datum'}, ${t.status}`;

  const konsole = [];
  console.error = (...a) => konsole.push(a.join(' '));
  addEventListener('error', e => konsole.push(e.message));
  addEventListener('unhandledrejection', e => konsole.push(String(e.reason)));

  try {
    for (let i = 0; i < 100 && !document.querySelector('#menu [aria-current]'); i++) await kurz();
    const [{ kuenstler }, { belege, termine }] = await Promise.all([lade('kuenstler.json'), lade('termine.json')]);
    const belegt = t => t.belege.some(b => /^https:/.test(belege[b]?.url || ''));
    const sichtbar = termine.filter(t => kuenstler[t.kuenstler] && belegt(t) && !vorbei(t));

    // Steht der Termin in der Liste, beim richtigen Künstler, mit Ort und Tag?
    const inListe = t =>
      alle('#list > section')
        .filter(s => s.querySelector('h2').textContent === kuenstler[t.kuenstler].name)
        .flatMap(s => alle('.ev', s))
        .some(z => {
          if (z.querySelector('.c').textContent !== t.stadt) return false;
          if (!t.datum_iso)
            return z.textContent.includes(
              /^\d{4}$/.test(t.datum) ? `${t.datum}, Datum offen` : t.datum || 'Datum offen'
            );
          const [j, m, d] = t.datum_iso.split('-').map(Number);
          const monat = new Date(j, m - 1, d).toLocaleDateString('de-DE', { month: 'long' });
          // „12. Juli 2027“, bei mehreren Tagen in einem Monat „12. bis Mi, 14. Juli 2027“
          return new RegExp(`(^|\\D)${d}\\. (bis \\w\\w, \\d+\\. )?${monat} ${j}`).test(z.textContent);
        });
    const pruefeListe = (soll, wann) => {
      for (const t of soll) ok(inListe(t), `${wann}: Termin fehlt (${wo(t)})`);
      const orte = new Set(soll.map(t => kuenstler[t.kuenstler].name + '|' + t.stadt));
      for (const s of alle('#list > section'))
        for (const c of alle('.ev .c', s)) {
          const ort = s.querySelector('h2').textContent + '|' + c.textContent;
          ok(orte.has(ort), `${wann}: ${ort} gehört nicht hierher`);
        }
    };
    pruefeListe(sichtbar, 'Alle');
    // Ticket-Karte: das nächste bestätigte Konzert mit Datum, egal in welcher Stadt
    const naechstes = sichtbar
      .filter(t => t.datum_iso && ['vvk', 'best', 'ausv', 'versch'].includes(t.status))
      .sort((a, b) => a.datum_iso.localeCompare(b.datum_iso))[0];
    if (naechstes) {
      const gleichauf = sichtbar.filter(t => t.datum_iso === naechstes.datum_iso);
      ok(
        gleichauf.some(t => $('tk-w').textContent.startsWith(t.stadt)) && /\d{4}/.test($('tk-d').textContent),
        `Ticket-Karte zeigt „${$('tk-w').textContent}“ statt ${wo(naechstes)}`
      );
      ok($('tk-l').textContent === 'Dein nächstes Konzert', `Ticket-Karte heißt „${$('tk-l').textContent}“`);
    }
    // Mehrere Abende in einer Zeile: Läuft für einen der Verkauf, muss die Stufe das sagen
    for (const z of alle('#list article.ev'))
      if (alle('.dates i', z).some(i => i.textContent === 'Vorverkauf läuft'))
        ok(z.querySelector('.badge').textContent.startsWith('Vorverkauf läuft'), `Stufe falsch: ${z.innerText}`);
    const pruefeVorbei = (soll, wann) => {
      const alt = document.querySelector('#list .past')?.textContent || '';
      for (const t of soll) ok(alt.includes(t.stadt), `${wann}: fehlt unter „Vorbei“ (${wo(t)})`);
    };
    const alt = termine.filter(t => kuenstler[t.kuenstler] && belegt(t) && vorbei(t));
    pruefeVorbei(alt, 'Alle');
    for (const t of termine.filter(t => !belegt(t)))
      ok($('warn').textContent.includes(t.stadt), `Termin ohne Beleg ohne Hinweis ausgeblendet (${wo(t)})`);

    // Jeder Filter zeigt genau die Termine, die dazu gehören, und das Zurücksetzen alle
    for (const k of Object.keys(kuenstler)) {
      document.querySelector(`#artists [data-a="${k}"]`).click();
      await kurz();
      pruefeListe(
        sichtbar.filter(t => t.kuenstler === k),
        `Filter ${k}`
      );
      pruefeVorbei(
        alt.filter(t => t.kuenstler === k),
        `Filter ${k}`
      );
    }
    document.querySelector('#artists [data-a=""]').click();
    const waehle = async (id, wert) => {
      $(id).value = wert;
      $(id).dispatchEvent(new Event('change'));
      await kurz();
    };
    for (const land of new Set(sichtbar.map(t => t.land))) {
      await waehle('land', land);
      ok($('land').value === land, `Land ${land} fehlt in der Auswahl`);
      pruefeListe(
        sichtbar.filter(t => t.land === land),
        `Land ${land}`
      );
    }
    await waehle('land', '');
    const stufe = s => (['vvk', 'best', 'ausv', 'versch'].includes(s) ? 'fest' : s);
    for (const s of new Set(sichtbar.map(t => stufe(t.status)))) {
      await waehle('status', s);
      pruefeListe(
        sichtbar.filter(t => stufe(t.status) === s),
        `Stufe ${s}`
      );
    }
    $('reset').click();
    await kurz();
    pruefeListe(sichtbar, 'Zurückgesetzt');

    // Kalender: Jeder Abend mit Datum und jeder Verkaufsstart steht in einer Datei, Abgesagtes in keiner
    const dateien = [];
    URL.createObjectURL = b => (dateien.push(b), 'data:,');
    HTMLAnchorElement.prototype.click = () => {};
    alle('[data-ics]').forEach(b => b.click());
    const ics = (await Promise.all(dateien.map(b => b.text())))
      .join('')
      .replace(/\r\n /g, '')
      .replace(/\\([,;\\])/g, '$1');
    const ereignisse = ics.split('BEGIN:VEVENT').slice(1);
    const eintrag = (t, zeit) =>
      ereignisse.some(e => e.includes(t.stadt) && e.includes(kuenstler[t.kuenstler].name) && e.includes(zeit));
    for (const t of sichtbar) {
      const zone = zoneVon(t.land);
      ok(ics.includes(`BEGIN:VTIMEZONE\r\nTZID:Europe/${zone}`) || !t.zeit, `Kalender: Zeitzone fehlt (${wo(t)})`);
      // Mit Uhrzeit ein Eintrag je Tag, sonst ein ganztägiger über alle Tage
      const tage = [];
      for (let d = t.datum_iso; d && (d === t.datum_iso || (t.zeit && d <= t.datum_bis));)
        (tage.push(d.replace(/-/g, '')), (d = new Date(Date.parse(d) + 864e5).toISOString().slice(0, 10)));
      for (const d of tage) {
        const beginn = t.zeit ? `TZID=Europe/${zone}:${d}T${t.zeit.replace(':', '')}00` : `DTSTART;VALUE=DATE:${d}\r\n`;
        ok(eintrag(t, beginn) === (t.status !== 'abg'), `Kalender: ${d} falsch (${wo(t)})`);
      }
      for (const v of t.verkauf || [])
        ok(
          eintrag(t, `TZID=Europe/Berlin:${v.start.replace(/[-:]/g, '')}00`) === (t.status !== 'abg'),
          `Kalender: Verkaufsstart falsch (${wo(t)})`
        );
    }
    ok(
      ics.split('\r\n').every(z => !z.includes('undefined')),
      'Kalender: „undefined“ im Text'
    );

    // Die nächsten Verkaufsstarts stehen über der Liste
    const grenze = new Date(Date.now() + 29 * 864e5).toISOString();
    for (const t of sichtbar)
      for (const v of t.verkauf || [])
        if (v.start.slice(0, 10) > heute && v.start < grenze)
          ok(
            $('soon').textContent.includes(t.stadt) === (t.status !== 'abg'),
            `„Bald im Vorverkauf“ falsch (${wo(t)})`
          );

    // Menü: immer genau eine Unterseite offen
    for (const a of alle('#menu a')) {
      location.hash = a.hash;
      await kurz();
      const offen = alle('[data-view]').filter(s => !s.hidden);
      ok(offen.length === 1 && '#' + offen[0].id === a.hash, `Menü ${a.hash} zeigt ${offen.map(s => s.id)}`);
    }
    location.hash = '#q-' + Object.keys(kuenstler)[0];
    await kurz();
    ok(document.querySelector(location.hash + ' details.sd').open, 'Anker öffnet die Künstlerkarte nicht');
    ok(!/\bundefined\b|\bNaN\b|\[object /.test(document.body.innerText), '„undefined“ oder „NaN“ auf der Seite');
  } catch (e) {
    fehler.push('Abbruch: ' + e.stack);
  }
  ok(!konsole.length, 'Konsole: ' + konsole.join(' | '));
  await fetch('ergebnis', { method: 'POST', body: JSON.stringify(fehler) });
})();
