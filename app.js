// Konzert-Radar: gesamte Logik der Seite. Daten kommen aus data/*.json, Regeln stehen in CLAUDE.md.
'use strict';
{
  // Status-Stufen: [Name, CSS-Klasse, Erklärung, Farbe im Filter, Filtergruppe]
  const SL = {
    vvk: ['Vorverkauf läuft', 'b-vvk', 'Datum und Halle offiziell, Tickets beim Erstverkäufer', 'var(--ok)', 'fest'],
    best: ['Bestätigt', 'b-best', 'Datum und Halle offiziell bestätigt', 'var(--ok)', 'fest'],
    ausv: ['Ausverkauft', 'b-ausv', 'offiziell ausverkauft, nur noch Wiederverkauf', 'var(--line)', 'fest'],
    versch: ['Verschoben', 'b-versch', 'neues Datum, gekaufte Tickets gelten meist weiter', 'var(--red)', 'fest'],
    ang: ['Stadt angekündigt', 'b-ang', 'vom Künstler genannt, Datum oder Halle offen', 'var(--red)', 'ang'],
    unb: ['Unbestätigt', 'b-unb', 'gelistet, aber nicht offiziell bestätigt', 'var(--sun)', 'unb'],
    ger: ['Gerücht', 'b-ger', 'kein offizieller Hinweis', 'var(--line)', 'ger'],
    abg: ['Abgesagt', 'b-abg', 'findet nicht statt', 'var(--line)', 'abg']
  };
  const SX = ['Status unklar', 'b-x', 'Status in den Daten nicht erkannt', 'var(--line)', 'ger'];
  const FG = {
    fest: ['Bestätigt', 'Datum und Halle stehen offiziell fest, auch bei „Ausverkauft“ und „Verschoben“', 'var(--ok)'],
    ang: ['Stadt angekündigt', SL.ang[2], 'var(--red)'],
    unb: ['Unbestätigt', SL.unb[2], 'var(--sun)'],
    ger: ['Gerücht', SL.ger[2], 'var(--line)'],
    abg: ['Abgesagt', SL.abg[2], 'var(--line)']
  };
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
  const https = u => /^https:\/\//.test(u || '');
  const lk = (u, t, c) =>
    `<a href="${esc(https(u) ? u : '#')}" target="_blank" rel="noopener noreferrer"${c ? ` class="${c}"` : ''}>${esc(t)}<span class="sr"> (neuer Tab)</span></a>`;
  // Pfeil an allem, was sich aufklappen lässt
  const CHEV =
    '<svg class="ic chev" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M6 9l6 6 6-6"/></svg>';
  const KAL =
    '<svg class="ic" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM4 10h16M8 3v4M16 3v4"/></svg>';
  // Quelle oder Beleg: mit "link": false nur als Text (z. B. wenn die Adresse inzwischen woandershin weiterleitet)
  const qlk = q =>
    q.link === false
      ? `<em class="nolink">${esc(q.name)} <small>(nicht verlinkt, leitet weiter)</small></em>`
      : lk(q.url, q.name);
  const $ = i => document.getElementById(i);
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const col = c => (/^#[0-9a-f]{3,8}$/i.test(c) ? c : '#999');
  const key = k => String(k).replace(/[^a-z0-9_-]/gi, '');
  const ISO = /^(\d{4})-(\d{2})-(\d{2})$/,
    ISOT = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;
  const iso = d => (ISO.test(d || '') ? d : '');
  const dfmt = d => {
    const m = ISO.exec(d || '');
    return m ? `${+m[3]}.${+m[2]}.${m[1]}` : esc(d);
  };
  const MON = ['Jan', 'Feb', 'März', 'Apr', 'Mai', 'Juni', 'Juli', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'],
    MONL = [
      'Januar',
      'Februar',
      'März',
      'April',
      'Mai',
      'Juni',
      'Juli',
      'August',
      'September',
      'Oktober',
      'November',
      'Dezember'
    ],
    WD = ['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa'];
  const dobj = d => {
    const m = ISO.exec(d || '');
    return m ? new Date(+m[1], m[2] - 1, +m[3]) : null;
  };
  const drange = (a, b) => {
    const x = dobj(a),
      y = dobj(b);
    if (!x || !y) return dlong(a);
    return x.getMonth() === y.getMonth() && x.getFullYear() === y.getFullYear()
      ? `${WD[x.getDay()]}, ${x.getDate()}. bis ${WD[y.getDay()]}, ${y.getDate()}. ${MONL[y.getMonth()]} ${y.getFullYear()}`
      : dlong(a) + ' bis ' + dlong(b);
  };
  const dlong = d => {
    const t = dobj(d);
    return t ? `${WD[t.getDay()]}, ${t.getDate()}. ${MONL[t.getMonth()]} ${t.getFullYear()}` : '';
  };
  const tfmt = s => {
    const m = ISOT.exec(s || '');
    if (!m) return esc(s);
    const t = new Date(+m[1], m[2] - 1, +m[3]);
    return `${WD[t.getDay()]} ${+m[3]}.${+m[2]}., ${m[4]}:${m[5]} Uhr`;
  };
  const jahr = s => (String(s || '').match(/\d{4}/) || [''])[0];
  const plural = n => (n === 1 ? 'Termin' : 'Termine');
  // Zähler sagt ehrlich, wie viele Termine schon ein Datum haben
  const countTxt = L => {
    const m = L.filter(e => iso(e.datum_iso)).length,
      o = L.length - m;
    return m && o ? `${m} mit Datum, ${o} offen` : `${L.length} ${plural(L.length)}${o ? ', Datum offen' : ''}`;
  };
  const ymd = t =>
    `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
  const addDays = (s, n) => {
    const t = dobj(s);
    if (!t) return s;
    t.setDate(t.getDate() + n);
    return ymd(t);
  };
  const getJ = u =>
    fetch(u, { cache: 'no-cache' }).then(r => {
      if (!r.ok) throw new Error(u);
      return r.json();
    });
  // Heute in Berlin (Gerätezeit, Zeitzone Europe/Berlin)
  let today;
  try {
    today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
  } catch (e) {
    today = ymd(new Date());
  }
  const nowBerlin = (() => {
    try {
      return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'short' })
        .format(new Date())
        .replace(' ', 'T');
    } catch (e) {
      return today + 'T00:00';
    }
  })();

  const sl = e => SL[e.status] || SX;
  const last = e => iso(e.datum_bis) || iso(e.datum_iso);
  // Vorbei: letzter Tag liegt vor heute. Abgesagt ohne Datum: 30 Tage nach der Absage ausblenden.
  const isPast = e => {
    const d = last(e);
    if (d) return d < today;
    return e.status === 'abg' && !!iso(e.geaendert) && addDays(e.geaendert, 30) < today;
  };
  const byDate = (a, b) => {
    const x = iso(a.datum_iso),
      y = iso(b.datum_iso);
    return x && y ? x.localeCompare(y) : x ? -1 : y ? 1 : 0;
  };

  // Vorverkauf je Termin: verkauf = [{art, start (JJJJ-MM-TTTHH:MM), weg, url}]; bei Absagen gilt keiner mehr
  const sales = e => (e.status === 'abg' ? [] : (e.verkauf || []).filter(v => ISOT.test(v.start || '')));
  const saleState = v => (v.start <= nowBerlin ? 'run' : v.start.slice(0, 10) <= addDays(today, 7) ? 'soon' : '');
  const daysTo = s => {
    const a = dobj(today),
      b = dobj(s.slice(0, 10));
    return a && b ? Math.round((b - a) / 864e5) : 0;
  };
  const saleTxt = v => {
    const s = saleState(v),
      d = daysTo(v.start);
    return `${esc(v.art || 'Vorverkauf')} ${s === 'run' ? 'läuft seit ' + tfmt(v.start) : tfmt(v.start) + (s === 'soon' ? (d === 0 ? ' (heute)' : d === 1 ? ' (morgen)' : ` (in ${d} Tagen)`) : '')}${v.weg ? ' · ' + esc(v.weg) : ''}`;
  };

  // Termin mit Datum und bekannter Halle: gleicher Schlüssel = gleiche Zeile und gleiche Kalenderdatei, sonst leer
  const hallKey = e =>
    iso(e.datum_iso) && e.halle && !/noch nicht bekannt|vermutet/.test(e.halle)
      ? [e.kuenstler, e.stadt, e.halle].join('|')
      : '';
  // Mehrere Abende desselben Künstlers in derselben Halle werden zu einer Zeile zusammengefasst
  function groupRows(list) {
    const out = [],
      idx = {};
    for (const e of list) {
      const k = hallKey(e);
      if (k && own(idx, k)) idx[k].push(e);
      else {
        const g = [e];
        out.push(g);
        if (k) idx[k] = g;
      }
    }
    return out;
  }
  const isRs = t => t.wiederverkauf === true || /wiederverkauf/i.test(t.name || '');
  function calBox(g) {
    const d = iso(g[0].datum_iso),
      t = dobj(d);
    if (!t) {
      const y = jahr(g[0].datum);
      return `<span class="cal open"><b>${esc(y || '?')}</b><span>Datum</span><small>offen</small></span>`;
    }
    // Abende direkt hintereinander im selben Monat als Spanne (12–14), sonst erster Abend und „+2“
    const z = dobj(iso(g[g.length - 1].datum_iso)),
      span =
        g.length > 1 &&
        z?.getMonth() === t.getMonth() &&
        g.every((e, i) => e.status !== 'abg' && e.datum_iso === addDays(d, i));
    return `<span class="cal"><b>${t.getDate()}${span ? '–' + z.getDate() : ''}</b><span>${MON[t.getMonth()]}${g.length > 1 && !span ? ' +' + (g.length - 1) : ''}</span><small>${span ? '' : WD[t.getDay()] + ' '}${t.getFullYear()}</small></span>`;
  }
  // Ohne Datum, Tickets und Verkaufsstart gibt es noch nichts zu tun: nur eine Zeile, Details zum Aufklappen
  const isOpen = g => g.every(e => !iso(e.datum_iso) && !(e.tickets || []).length && !sales(e).length);

  // Offizielle Kanäle: Handle aus den Daten, sonst Suche nach dem Künstlernamen auf der Plattform
  const H = h => (/^[A-Za-z0-9._-]{1,60}$/.test(h || '') ? h : '');
  function social(x, q) {
    const so = x.social || {},
      ig = H(so.instagram || x.instagram);
    return [
      [
        'Instagram',
        ig ? 'https://www.instagram.com/' + ig + '/' : 'https://www.instagram.com/explore/search/keyword/?q=' + q,
        ig
      ],
      ['X', H(so.x) ? 'https://x.com/' + H(so.x) : 'https://x.com/search?q=' + q, H(so.x)],
      [
        'YouTube',
        H(so.youtube)
          ? 'https://www.youtube.com/@' + H(so.youtube)
          : 'https://www.youtube.com/results?search_query=' + q,
        H(so.youtube)
      ],
      [
        'TikTok',
        H(so.tiktok) ? 'https://www.tiktok.com/@' + H(so.tiktok) : 'https://www.tiktok.com/search?q=' + q,
        H(so.tiktok)
      ],
      [
        'Facebook',
        H(so.facebook) ? 'https://www.facebook.com/' + H(so.facebook) : 'https://www.facebook.com/search/top?q=' + q,
        H(so.facebook)
      ]
    ]
      .map(([t, u, h]) => lk(u, h ? t + ' @' + h : t + '-Suche', 'pill'))
      .join('');
  }

  const icsEsc = s =>
    String(s ?? '')
      .replace(/[\\;,]/g, c => '\\' + c)
      .replace(/\r\n|\r|\n/g, '\\n');
  // Zeitzone je Land: `zeit` ist die Ortszeit der Halle (Verkaufsstarts sind deutsche Zeit)
  const TZ = {
    'Europe/Berlin': ['+0100', '+0200', 'CET', 'CEST', '02', '03'],
    'Europe/London': ['+0000', '+0100', 'GMT', 'BST', '01', '02'],
    'Europe/Lisbon': ['+0000', '+0100', 'WET', 'WEST', '01', '02'],
    'Europe/Dublin': ['+0000', '+0100', 'GMT', 'IST', '01', '02'],
    'Europe/Helsinki': ['+0200', '+0300', 'EET', 'EEST', '03', '04']
  };
  const LTZ = {
    Großbritannien: 'Europe/London',
    'Vereinigtes Königreich': 'Europe/London',
    England: 'Europe/London',
    Schottland: 'Europe/London',
    Wales: 'Europe/London',
    Nordirland: 'Europe/London',
    Portugal: 'Europe/Lisbon',
    Irland: 'Europe/Dublin',
    Finnland: 'Europe/Helsinki',
    Griechenland: 'Europe/Helsinki',
    Rumänien: 'Europe/Helsinki',
    Bulgarien: 'Europe/Helsinki',
    Estland: 'Europe/Helsinki',
    Lettland: 'Europe/Helsinki',
    Litauen: 'Europe/Helsinki',
    Zypern: 'Europe/Helsinki'
  };
  const vtz = id => {
    const [a, b, n1, n2, h1, h2] = TZ[id];
    return `BEGIN:VTIMEZONE\r\nTZID:${id}\r\nBEGIN:DAYLIGHT\r\nTZOFFSETFROM:${a}\r\nTZOFFSETTO:${b}\r\nTZNAME:${n2}\r\nDTSTART:19700329T${h1}0000\r\nRRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU\r\nEND:DAYLIGHT\r\nBEGIN:STANDARD\r\nTZOFFSETFROM:${b}\r\nTZOFFSETTO:${a}\r\nTZNAME:${n1}\r\nDTSTART:19701025T${h2}0000\r\nRRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n`;
  };
  // Zeilen über 75 Byte falten (RFC 5545)
  const fold = t =>
    t
      .split('\r\n')
      .map(l => {
        const enc = new TextEncoder(),
          P = [];
        let cur = '',
          n = 0;
        for (const ch of l) {
          const b = enc.encode(ch).length;
          if (n + b > (P.length ? 74 : 75)) {
            P.push(cur);
            cur = '';
            n = 0;
          }
          cur += ch;
          n += b;
        }
        P.push(cur);
        return P.join('\r\n ');
      })
      .join('\r\n');
  const icsId = e =>
    key(
      (e.kuenstler + '-' + e.stadt + '-' + (e.datum_iso || 'offen'))
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/ß/g, 'ss')
        .replace(/\s+/g, '-')
    );
  // Text der Kalenderdatei, leer ohne Datum und Verkaufsstart. A = Künstlerliste.
  // Alle Abende einer Zeile landen in einer einzigen Datei (mehrere Downloads blockieren Safari und Firefox oft)
  function icsText(list, A) {
    const stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z',
      ev = [],
      used = new Set(['Europe/Berlin']);
    for (const e of list) {
      const x = A[e.kuenstler],
        id = icsId(e);
      const where = [e.halle, e.stadt].filter(Boolean).join(', ');
      const tz = LTZ[e.land] || 'Europe/Berlin';
      if (iso(e.datum_iso)) {
        const z = /^(\d{2}):(\d{2})$/.exec(e.zeit || '');
        // Mit Uhrzeit und datum_bis: ein Eintrag je Abend
        const days = [e.datum_iso];
        if (z)
          for (
            let d = addDays(e.datum_iso, 1), i = 0;
            iso(e.datum_bis) && d <= e.datum_bis && i < 31;
            d = addDays(d, 1), i++
          )
            days.push(d);
        if (z) used.add(tz);
        days.forEach((day, j) =>
          ev.push(
            `BEGIN:VEVENT\r\nUID:${id}${j ? '-' + j : ''}@konzert-radar\r\nDTSTAMP:${stamp}\r\n${z ? `DTSTART;TZID=${tz}:${day.replace(/-/g, '')}T${z[1]}${z[2]}00\r\nDURATION:PT3H` : `DTSTART;VALUE=DATE:${e.datum_iso.replace(/-/g, '')}\r\nDTEND;VALUE=DATE:${addDays(last(e) || e.datum_iso, 1).replace(/-/g, '')}`}\r\nSUMMARY:${icsEsc(x.name + ' in ' + e.stadt)}\r\nLOCATION:${icsEsc(where)}\r\nDESCRIPTION:${icsEsc(sl(e)[0] + '. ' + (e.hinweis || ''))}\r\nEND:VEVENT\r\n`
          )
        );
      }
      sales(e).forEach((v, i) => {
        const t = v.start.replace(/[-:]/g, '') + '00';
        ev.push(
          `BEGIN:VEVENT\r\nUID:${id}-vk${i}@konzert-radar\r\nDTSTAMP:${stamp}\r\nDTSTART;TZID=Europe/Berlin:${t}\r\nDURATION:PT30M\r\nSUMMARY:${icsEsc((v.art || 'Vorverkauf') + ': ' + x.name + ' ' + e.stadt)}\r\nDESCRIPTION:${icsEsc((v.weg || '') + (https(v.url) ? ' ' + v.url : ''))}\r\nBEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:${icsEsc((v.art || 'Vorverkauf') + ' startet gleich')}\r\nTRIGGER:-PT15M\r\nEND:VALARM\r\nEND:VEVENT\r\n`
        );
      });
    }
    if (!ev.length) return '';
    return (
      fold(
        'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Konzert-Radar//DE\r\nCALSCALE:GREGORIAN\r\n' +
          [...used].map(vtz).join('') +
          ev.join('') +
          'END:VCALENDAR'
      ) + '\r\n'
    );
  }

  // Version und Commit aus version.json (den Commit trägt der Pages-Workflow ein; ohne Commit steht „dev“ da)
  const REPO_URL = 'https://github.com/dazzah87/dpKonzertRadar';
  getJ('version.json')
    .then(v => {
      const n = /^\d+\.\d+\.\d+$/.test(v?.version || '') ? v.version : '',
        c = /^[0-9a-f]{7,40}$/.test(v?.commit || '') ? v.commit : '';
      if (!n) return;
      $('ver').innerHTML =
        `Version ${esc(n)} · ${c ? `<a href="${REPO_URL}/commit/${c}" target="_blank" rel="noopener noreferrer" title="Commit ${c}">${c.slice(0, 7)}<span class="sr"> (neuer Tab)</span></a>` : 'dev'}`;
    })
    .catch(() => {});

  // Bis die Daten da sind, hält die Seite den Platz frei (index.html: .laedt, aria-busy)
  const fertig = () => {
    $('kopf').classList.remove('laedt');
    $('main').removeAttribute('aria-busy');
    $('land').disabled = $('status').disabled = false;
  };
  const kopfFehler = t => {
    $('h1').textContent = t;
    $('lead').textContent = 'Das liegt meist an der Verbindung und heißt nicht, dass nichts ansteht.';
    $('tk').hidden = true;
    $('intro').classList.remove('sr');
  };
  $('main').addEventListener('click', e => e.target.closest('[data-reload]') && location.reload());

  // Jede Datei für sich laden: fällt eine aus, zeigt die Seite trotzdem, was da ist
  Promise.allSettled([
    getJ('data/kuenstler.json'),
    getJ('data/termine.json'),
    getJ('data/aenderungen.json'),
    getJ('data/portale.json')
  ])
    .then(R => {
      const bad = R.map((r, i) =>
        r.status === 'rejected' ? ['Künstlerliste', 'Termine', 'Änderungsprotokoll', 'Ticketportale'][i] : ''
      ).filter(Boolean);
      const [K, T, L, PO] = R.map(r =>
        r.status === 'fulfilled' && r.value && typeof r.value === 'object' ? r.value : {}
      );
      if (R[0].status === 'rejected') throw new Error('data/kuenstler.json');
      if (bad.length) {
        console.error('Konzert-Radar: nicht geladen:', bad.join(', '));
        $('warn').innerHTML =
          `<div class="empty" style="margin:0 0 20px"><b>Nicht alles konnte geladen werden: ${esc(bad.join(', '))}.</b><p>Der Rest wird angezeigt. Bitte die Seite neu laden, sonst später noch einmal vorbeischauen.</p><button type="button" data-reload>Neu laden</button></div>`;
      }
      // Ohne Termine wären Zähler und Leermeldungen falsch: dann nur sagen, dass sie fehlen
      const ohneT = R[1].status === 'rejected';
      const A = K.kuenstler || {},
        src = T.belege || {},
        log = L.aenderungen || [],
        stand = L.stand || '',
        start = L.erster_stand || stand;
      // Ein Termin ohne gültigen Beleg (Schlüssel in belege mit https-Adresse) wird ausgeblendet und gemeldet
      const hasBeleg = e => (Array.isArray(e.belege) ? e.belege : []).some(k => own(src, k) && https(src[k]?.url));
      (T.termine || []).forEach(e => {
        if (!own(A, e.kuenstler))
          console.warn('Konzert-Radar: unbekannter Künstler, ausgeblendet:', e.kuenstler, e.stadt);
      });
      const KNOWN = (T.termine || []).filter(e => own(A, e.kuenstler)),
        ALL = KNOWN.filter(hasBeleg),
        NOB = KNOWN.filter(e => !hasBeleg(e));
      if (NOB.length) {
        NOB.forEach(e =>
          console.warn(
            'Konzert-Radar: Termin ohne gültigen Beleg ausgeblendet:',
            A[e.kuenstler].name,
            e.stadt,
            e.datum_iso || e.datum || ''
          )
        );
        $('warn').insertAdjacentHTML(
          'beforeend',
          `<div class="empty" role="status" style="margin:0 0 20px;padding:14px 18px"><b>${NOB.length === 1 ? '1 Termin' : NOB.length + ' Termine'} ohne Beleg ausgeblendet.</b><p style="margin:4px 0 0">Jeder Termin braucht eine Quelle. Betroffen: ${esc(NOB.map(e => A[e.kuenstler].name + ' in ' + (e.stadt || '?')).join(', '))}.</p></div>`
        );
      }
      ALL.forEach(e => {
        if (e.status && !own(SL, e.status)) console.warn('Konzert-Radar: unbekannter Status', e.status, e.stadt);
      });
      const E = ALL.filter(e => !isPast(e)),
        PAST = ALL.filter(isPast);
      // „Neu seit deinem letzten Besuch“: gemerkt wird nur der Prüfstand, den du zuletzt gesehen hast
      let seen = '';
      try {
        const v = JSON.parse(localStorage.getItem('kr-b') || 'null'),
          vs = v && ISO.test(v.s || '') ? v.s : '',
          vp = v && ISO.test(v.p || '') ? v.p : '';
        if (vs && vs < stand) {
          seen = vs;
          localStorage.setItem('kr-b', JSON.stringify({ s: stand, p: vs }));
        } else {
          seen = vs === stand ? vp : '';
          if (!vs || vs !== stand) localStorage.setItem('kr-b', JSON.stringify({ s: stand, p: '' }));
        }
      } catch (e) {}
      const yday = addDays(stand, -1);
      const isNew = d => !!d && d > start && (seen ? d > seen : d >= yday);
      const sinceTxt = seen ? `seit deinem letzten Besuch (Stand ${dfmt(seen)})` : 'seit gestern';
      const evNew = e => isNew(e.seit) || isNew(e.geaendert);

      document.querySelectorAll('[data-stand]').forEach(e => (e.textContent = dfmt(stand)));
      $('geprueft').hidden = !stand;
      let st = { a: '', land: '', s: '' };
      try {
        const v = JSON.parse(localStorage.getItem('kr-f') || '{}');
        for (const k of ['a', 'land', 's']) if (typeof v?.[k] === 'string') st[k] = v[k];
      } catch (e) {}
      if (!own(A, st.a)) st.a = '';
      if (!own(FG, st.s)) st.s = '';
      if (!E.some(e => e.land === st.land)) st.land = '';
      const cnt = k => E.filter(e => e.kuenstler === k && e.status !== 'abg').length;
      const lands = [...new Set(E.map(e => e.land))].sort((a, b) =>
        a === 'Deutschland' ? -1 : b === 'Deutschland' ? 1 : a.localeCompare(b, 'de')
      );
      $('land').innerHTML =
        '<option value="">Alle Länder</option>' + lands.map(l => `<option>${esc(l)}</option>`).join('');

      // Kalenderdatei (.ics) im Browser erzeugen, ohne fremden Dienst
      let dl = null;
      try {
        window.claude?.use?.('downloads').then(
          x => {
            dl = x;
          },
          () => {}
        );
      } catch (e) {}
      function ics(list) {
        const txt = icsText(list, A),
          id = icsId(list[0]);
        if (!txt) return;
        // In der Claude-Vorschau geht ein Download nur über die Plattform; auf GitHub Pages über einen normalen Link
        if (dl) {
          dl.save({ filename: id + '.ics', data: txt }).catch(() => {});
          return;
        }
        const b = new Blob([txt], { type: 'text/calendar' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(b);
        a.download = id + '.ics';
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
          URL.revokeObjectURL(a.href);
          a.remove();
        }, 1000);
      }

      // Alle künftigen Verkaufsstarts, der früheste zuerst
      const upcoming = () =>
        E.flatMap(e =>
          sales(e)
            .filter(v => v.start > nowBerlin)
            .map(v => ({ e, v }))
        ).sort((a, b) => a.v.start.localeCompare(b.v.start));

      // Kopfzeile und Ticket-Karte aus den Daten: das nächste bestätigte Konzert mit Datum, egal in welcher Stadt.
      // Gibt es keins: Berlin, sonst Deutschland, sonst Europa
      let zumTermin = null;
      function head() {
        const ok = E.filter(e => !['abg', 'ger'].includes(e.status) && own(SL, e.status)).sort(byDate);
        const berlin = ok.filter(e => e.entfernung === 'in Berlin'),
          de = ok.filter(e => e.land === 'Deutschland');
        const fest = ok.find(e => iso(e.datum_iso) && SL[e.status][4] === 'fest'),
          // Ausverkauft, aber am selben Ort läuft für einen anderen Abend der Verkauf: diesen zeigen
          frei =
            fest?.status === 'ausv' && ok.find(e => e.status === 'vvk' && hallKey(e) && hallKey(e) === hallKey(fest));
        const pick = frei || fest || berlin[0] || de[0] || ok[0];
        const deN = de.length,
          deFest = de.filter(e => SL[e.status][4] === 'fest').length;
        const soon = upcoming();
        if (ohneT) return kopfFehler('Die Termine konnten nicht geladen werden.');
        if (!pick) {
          $('h1').textContent = 'Gerade ist keiner deiner Künstler in Europa angekündigt.';
          $('lead').textContent =
            'Sobald es Neuigkeiten gibt, stehen sie hier. Die Seite wird morgens und abends geprüft.';
          $('tk').hidden = true;
          $('intro').classList.remove('sr');
          return;
        }
        const x = A[pick.kuenstler],
          d = iso(pick.datum_iso),
          yr = d ? d.slice(0, 4) : jahr(pick.datum),
          dd = dobj(d),
          s = pick.status;
        const inCity = pick.entfernung === 'in Berlin' ? 'in Berlin' : 'in ' + pick.stadt;
        // Überschrift nennt die Zahl, die Ticket-Karte daneben den Künstler: so steht der Name nur einmal oben
        const euN = E.filter(e => e.status !== 'abg').length;
        $('h1').textContent = deN
          ? (deN === 1 ? 'Ein Termin' : `${deN} Termine`) + ' in Deutschland.'
          : (euN === 1 ? 'Ein Termin' : `${euN} Termine`) + ' in Europa.';
        const lead = [];
        lead.push(
          deN
            ? (deFest ? `${deFest} davon bestätigt` : 'Noch keiner bestätigt') + `, ${euN} in ganz Europa.`
            : 'In Deutschland ist noch nichts angekündigt.'
        );
        if (soon[0])
          lead.push(
            `Nächster Vorverkauf: ${A[soon[0].e.kuenstler].name} ${soon[0].e.stadt}, ${tfmt(soon[0].v.start)}.`
          );
        $('lead').textContent = lead.join(' ');
        const ps = sales(pick)
            .slice()
            .sort((a, b) => (a.start < b.start ? -1 : 1)),
          next = ps.find(v => v.start > nowBerlin),
          run = ps.find(v => v.start <= nowBerlin);
        // Ohne Datum ist es noch kein „nächstes Konzert“
        $('tk-l').textContent = !d
          ? `In ${pick.entfernung === 'in Berlin' ? 'Berlin' : pick.land === 'Deutschland' ? 'Deutschland' : 'Europa'} ${s === 'unb' ? 'gelistet, nicht bestätigt' : 'angekündigt'}`
          : fest || pick.entfernung === 'in Berlin'
            ? 'Dein nächstes Konzert'
            : pick.land === 'Deutschland'
              ? 'Nächstes Konzert in Deutschland'
              : 'Nächstes Konzert in Europa';
        $('tk-c').textContent = x.name;
        $('tk-w').textContent =
          pick.stadt +
          (pick.land && pick.land !== 'Deutschland' ? ', ' + pick.land : '') +
          (pick.tour ? ' · ' + pick.tour : '');
        $('tk-d').textContent = d
          ? dlong(d) + (pick.zeit ? ', ' + pick.zeit + '\u00a0Uhr' : '')
          : (yr ? yr + ', ' : '') + 'Datum offen';
        $('tk-o').textContent =
          /noch nicht bekannt/.test(pick.halle || '') || !pick.halle ? 'Halle noch nicht bekannt' : pick.halle;
        $('tk-t').textContent =
          s === 'ausv'
            ? 'Ausverkauft'
            : s === 'vvk' || (run && pick.tickets?.length)
              ? 'Vorverkauf läuft'
              : next
                ? `${next.art || 'Vorverkauf'} ab ${tfmt(next.start)}`
                : pick.tickets?.length
                  ? 'Tickets verfügbar'
                  : 'Vorverkauf noch nicht gestartet';
        // Weg zum Termin in der Liste, dort stehen die Tickets
        zumTermin = pick.tickets?.length && ['vvk', 'best', 'versch'].includes(s) ? pick : null;
        $('tk-go').hidden = !zumTermin;
        $('tk-s').textContent = dd ? `${dd.getDate()}.${dd.getMonth() + 1}.` : SL[s][0];
        $('tk-ss').textContent = dd ? String(dd.getFullYear()) : s === 'ang' ? '' : SL[s][2];
      }

      const passt = e =>
        (!st.a || e.kuenstler === st.a) && (!st.land || e.land === st.land) && (!st.s || sl(e)[4] === st.s);
      function soonbox() {
        const lim = addDays(today, 30),
          L = upcoming().filter(o => o.v.start.slice(0, 10) <= lim && passt(o.e));
        const G = new Map();
        for (const o of L) {
          const k = o.e.kuenstler + '|' + (o.v.art || '') + '|' + o.v.start + '|' + (o.v.weg || '');
          if (!G.has(k)) G.set(k, { e: o.e, v: o.v, c: [] });
          const c = G.get(k).c;
          if (!c.includes(o.e.stadt)) c.push(o.e.stadt);
        }
        $('soon').innerHTML = G.size
          ? `<div class="soonbox"><b>Bald im Vorverkauf</b><ul>${[...G.values()].map(o => `<li><b style="display:inline">${esc(A[o.e.kuenstler].name)}, ${esc(o.c.join(', '))}:</b> ${saleTxt(o.v)}${o.v.url ? ' · ' + lk(o.v.url, 'Hier entlang') : ''}</li>`).join('')}</ul></div>`
          : '';
      }

      function changes() {
        const recent = log.filter(c => isNew(c.datum)),
          rest = log.filter(c => !isNew(c.datum));
        const item = c =>
          `<li${isNew(c.datum) ? ' class="new"' : ''}><time>${dfmt(c.datum)}</time><span>${c.kuenstler && own(A, c.kuenstler) ? `<span class="dot" style="background:${col(A[c.kuenstler].farbe)}"></span><b>${esc(A[c.kuenstler].name)}:</b> ` : ''}${esc(c.text)}${c.url ? ' ' + lk(c.url, 'Beleg') : ''}</span></li>`;
        $('menu-neu').innerHTML = recent.length ? ` <span class="nb">${recent.length}</span>` : '';
        $('neu-log').innerHTML =
          (recent.length
            ? `<p class="newsum"><span class="nb">Neu</span> ${recent.length} ${recent.length === 1 ? 'Änderung' : 'Änderungen'} ${sinceTxt}</p>`
            : `<p class="newsum">${seen ? 'Seit deinem letzten Besuch' : 'Seit gestern'} hat sich nichts geändert. Letzte Prüfung: ${dfmt(stand)}.</p>`) +
          `<ol class="log">${recent.concat(rest).slice(0, 30).map(item).join('')}</ol>`;
      }

      function presale(k, x) {
        const p = x.vorverkauf;
        if (!p) return '';
        const W = p.wege || [];
        // Oben nur die Schritte (`aktion`, sonst der volle Text), Erklärung und Quellen eingeklappt darunter
        return `<ul class="steps">${W.map(w => `<li>${https(w.url) ? lk(w.url, w.aktion || w.text) : esc(w.aktion || w.text)}</li>`).join('')}</ul><details class="more"><summary>Hintergrund und Quellen</summary><p class="ps">${esc(p.kurz)}</p><ul class="pw">${W.map(w => `<li>${esc(w.text)}${w.beleg || w.quelle ? ` <span>${w.beleg ? lk(w.beleg, 'Quelle: ' + (w.quelle || 'Beleg')) : 'Quelle: ' + esc(w.quelle)}</span>` : ''}</li>`).join('')}</ul></details>`;
      }

      function srcs() {
        const ks = Object.keys(A);
        // Foto nur aus img/ (lokal, freie Lizenz) mit Bildnachweis; ohne Foto bleibt der farbige Punkt
        const foto = x => {
          const f = x.foto;
          return f && /^img\/[a-z0-9_-]+\.(webp|jpg|png)$/.test(f.datei || '') ? f : null;
        };
        const credit = f =>
          `<p class="cr">Foto: ${https(f.quelle) ? lk(f.quelle, f.urheber || 'Wikimedia Commons') : esc(f.urheber || '')}, ${https(f.lizenz_url) ? lk(f.lizenz_url, f.lizenz || 'Lizenz') : esc(f.lizenz || '')}${f.bearbeitet ? ', ' + esc(f.bearbeitet) : ''}</p>`;
        // Karte: sichtbar nur Foto, Name und Kurztext; alles andere klappt man über den Kopf auf
        const card = (k, x, body, id, sub) => {
          const f = foto(x);
          return `<section class="sc${f ? ' has-ph' : ''}"${id ? ` id="${id}"` : ''}><details class="sd"><summary class="sc-h">${f ? `<img class="ph" src="${esc(f.datei)}" alt="" width="64" height="64" loading="lazy" decoding="async" style="--c:${col(x.farbe)}">` : ''}<div><h3>${f ? '' : `<span class="dot" style="background:${col(x.farbe)}"></span>`}${esc(x.name)}</h3><div class="meta">${esc(sub || x.status)}</div></div>${CHEV}</summary><div class="sb">${body}</div></details>${f ? credit(f) : ''}</section>`;
        };
        $('tipps-list').innerHTML = ks
          .map(k => {
            const x = A[k],
              n = (x.vorverkauf?.wege || []).length;
            return card(
              k,
              x,
              presale(k, x) ||
                '<p class="ps" style="margin-top:12px">Für diesen Künstler ist noch kein Presale-Weg belegt.</p>',
              '',
              n ? (n === 1 ? '1 Tipp' : n + ' Tipps') : 'Noch keine Tipps'
            );
          })
          .join('');
        // Quellen als Künstlerkarte: Zahlen oben, Treffer kurz, Quellen ohne Treffer eingeklappt als Namen
        // geprueft = Datum der letzten Prüfung dieser Quelle (JJJJ-MM-TT)
        const gp = c => (iso(c.geprueft) ? `geprüft am ${dfmt(c.geprueft)}` : '');
        const hitc = c =>
          `<div class="qt">${qlk(c)}<span>${esc(c.ergebnis)}${gp(c) ? ` <small class="qg">${gp(c)}</small>` : ''}</span></div>`;
        const chip = c => {
          const t = esc([c.ergebnis, gp(c)].filter(Boolean).join(' · '));
          return c.link === false
            ? `<span class="qc" title="${t}">${esc(c.name)}</span>`
            : lk(c.url, c.name, 'qc').replace('<a ', `<a title="${t}" `);
        };
        $('srcs').innerHTML = ks
          .map(k => {
            const x = A[k],
              q = encodeURIComponent(x.suchbegriff || x.name),
              list = x.quellen || [],
              hit = list.filter(c => c.treffer),
              rest = list.filter(c => !c.treffer);
            return card(
              k,
              x,
              `<div class="qn"><div><b>${list.length}</b><span>Quellen geprüft</span></div><div class="${hit.length ? 'on' : ''}"><b>${hit.length}</b><span>mit Treffer</span></div></div>` +
                (hit.length
                  ? `<details class="qd"><summary>${hit.length} Quellen mit Treffer</summary><div class="qts">${hit.map(hitc).join('')}</div></details>`
                  : '<p class="qnone">Keine Quelle nennt einen Termin im Gebiet.</p>') +
                (rest.length
                  ? `<details class="qd"><summary>${rest.length} Quellen ohne Treffer${(g =>
                      g ? ` <small class="qg">zuletzt geprüft am ${dfmt(g)}</small>` : '')(
                      rest
                        .map(c => iso(c.geprueft))
                        .sort()
                        .pop()
                    )}</summary><p class="qcs">${rest.map(chip).join('')}</p></details>`
                  : '') +
                `<nav class="qa-s" aria-label="Social Media von ${esc(x.name)}">${social(x, q)}</nav>`,
              'q-' + key(k)
            );
          })
          .join('');
      }

      // Ticketportale nach Kategorien (allgemein, nicht je Künstler)
      function portale() {
        const P = Array.isArray(PO.portale) ? PO.portale : [];
        $('portale-list').innerHTML = P.map(
          c =>
            `<details class="sc pk"><summary><h3>${esc(c.kategorie)}</h3><span class="meta">${(c.eintraege || []).length}<span class="sr"> Einträge</span></span>${CHEV}</summary>${c.hinweis ? `<div class="meta">${esc(c.hinweis)}</div>` : ''}<ul class="ql">${(c.eintraege || []).map(x => `<li>${lk(x.url, x.name)}${x.notiz ? `<span class="${x.warnung ? 'hit' : ''}">${x.warnung ? '<svg class="ic" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" focusable="false" style="vertical-align:-2px;margin-right:4px"><path d="M12 3 2 20h20zM12 9v5M12 17v.01"/></svg><span class="sr">Achtung: </span>' : ''}${esc(x.notiz)}</span>` : ''}</li>`).join('')}</ul></details>`
        ).join('');
        $('portale-i').hidden = !P.length;
      }
      // Quelle vorschlagen: baut einen vorausgefüllten GitHub-Issue-Link, sendet selbst nichts
      const REPO = REPO_URL + '/issues/new';
      function suggest() {
        $('sg-a').innerHTML =
          '<option value="">Alle / allgemein</option>' +
          Object.entries(A)
            .map(([k, x]) => `<option value="${esc(k)}">${esc(x.name)}</option>`)
            .join('');
        const upd = () => {
          const u = $('sg-u').value.trim(),
            ok = /^https:\/\/[^\s<>"]+\.[^\s<>"]+$/.test(u),
            a = $('sg-a').value,
            n = $('sg-n').value.trim().slice(0, 500);
          const name = a && own(A, a) ? A[a].name : 'allgemein';
          const title = 'Quelle: ' + (u.replace(/^https:\/\/(www\.)?/, '').split(/[/?#]/)[0] || '') + ' (' + name + ')';
          const body = `Neue Quelle für das Konzert-Radar\n\nURL: ${u}\nKünstler: ${name}\nNotiz: ${n || '-'}\n\nBitte prüfen und bei Eignung in data/kuenstler.json oder data/portale.json aufnehmen.`;
          $('sg-t').value = title + '\n\n' + body;
          const l = $('sg-go');
          l.href = ok
            ? REPO +
              '?template=quelle.yml&title=' +
              encodeURIComponent(title) +
              '&url=' +
              encodeURIComponent(u) +
              '&kuenstler=' +
              encodeURIComponent(name) +
              '&notiz=' +
              encodeURIComponent(n)
            : '#';
          l.setAttribute('aria-disabled', String(!ok));
          $('sg-m').textContent = u && !ok ? 'Bitte eine vollständige Adresse mit https:// eingeben.' : '';
        };
        ['sg-u', 'sg-a', 'sg-n'].forEach(i => $(i).addEventListener('input', upd));
        upd();
        $('sg-go').addEventListener('click', e => {
          if ($('sg-go').getAttribute('aria-disabled') === 'true') {
            e.preventDefault();
            $('sg-m').textContent = 'Bitte zuerst eine Adresse mit https:// eingeben.';
            $('sg-u').focus();
          }
        });
        $('sg-c').addEventListener('click', () => {
          const t = $('sg-t');
          (navigator.clipboard?.writeText(t.value) || Promise.reject()).then(
            () => {
              $('sg-m').textContent = 'Text kopiert.';
            },
            () => {
              t.hidden = false;
              t.select();
              $('sg-m').textContent = 'Text markiert, bitte selbst kopieren.';
            }
          );
        });
      }
      function controls() {
        $('artists').innerHTML =
          `<button class="ab" data-a="" aria-pressed="${!st.a}"><b>Alle</b><span class="n">${cntAll()}<span class="sr"> ${plural(cntAll())}</span></span></button>` +
          Object.entries(A)
            .map(([k, x]) => {
              const c = cnt(k),
                nw = E.some(e => e.kuenstler === k && evNew(e)) || log.some(l => l.kuenstler === k && isNew(l.datum));
              return `<button class="ab" data-a="${esc(k)}" aria-pressed="${st.a === k}" title="${esc(c ? c + ' ' + plural(c) + ' in Europa' : x.status)}"><b>${esc(x.name)}</b>${nw ? '<i class="nb">Neu</i>' : ''}<span class="n${c ? '' : ' zero'}">${c}<span class="sr"> ${plural(c)}</span></span></button>`;
            })
            .join('');
        const groups = Object.keys(FG).filter(g => g !== 'abg' || E.some(e => e.status === 'abg'));
        if (!groups.includes(st.s)) st.s = '';
        $('status').innerHTML =
          '<option value="">Alle Stufen</option>' +
          groups.map(g => `<option value="${g}">${esc(FG[g][0])}</option>`).join('');
        $('status').value = st.s;
        $('land').value = st.land;
      }
      // Mehr zum gewählten Künstler: steht unter seinem Namen bzw. im Kasten „keine Termine“
      function mehr() {
        const x = A[st.a];
        return `<p>${esc(x.text)}</p><nav class="acts" aria-label="Mehr zu ${esc(x.name)}"><a href="#portale"><svg class="ic" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="M3 8a2 2 0 0 0 2-2h14a2 2 0 0 0 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 0-2 2H5a2 2 0 0 0-2-2v-2a2 2 0 0 0 0-4zM14 6v12"/></svg>Ticketportale</a><a href="#tipps"><svg class="ic" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.4 1 1.1 1 1.9V16h5v-.2c0-.8.4-1.5 1-1.9A6 6 0 0 0 12 3z"/></svg>Presale-Tipps</a><a href="#q-${key(st.a)}"><svg class="ic" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4"/></svg>${(x.quellen || []).length} geprüfte Quellen</a></nav>`;
      }
      const cntAll = () => E.filter(e => e.status !== 'abg').length;

      // Was aufgeklappt ist, bleibt es beim Filtern: Die Liste wird dabei jedes Mal neu gebaut
      const offen = new Set();
      const auf = k => ` data-k="${k}"${offen.has(k) ? ' open' : ''}`;
      $('list').addEventListener(
        'toggle',
        e => {
          const k = e.target.dataset.k;
          if (k) offen[e.target.open ? 'add' : 'delete'](k);
        },
        true
      );

      function row(g) {
        const e = g[0],
          x = A[e.kuenstler],
          sts = [...new Set(g.map(v => v.status))],
          // Mehrere Abende: Läuft für einen noch der Verkauf, ist das die wichtigste Auskunft
          b =
            sts.length === 1
              ? sl(e)
              : sts.includes('vvk')
                ? SL.vvk
                : g.some(v => SL[v.status]?.[4] === 'fest')
                  ? SL.best
                  : sl(e);
        const nw = g.some(evNew),
          allOff = g.every(v => v.status === 'abg');
        const d = iso(e.datum_iso),
          noVenue = !e.halle || /noch nicht bekannt/.test(e.halle);
        const tks = [...new Map(g.flatMap(v => v.tickets || []).map(t => [t.url, t])).values()];
        const prim = tks.filter(t => !isRs(t)),
          rs = tks.filter(isRs);
        // Schwache Quellen zuletzt; ab fünf stehen nur die ersten drei offen da
        const bel = [...new Set(g.flatMap(v => v.belege || []))]
          .filter(k => own(src, k))
          .sort((a, b) => (src[a].schwach === true) - (src[b].schwach === true));
        const zeig = bel.length > 4 ? 3 : bel.length;
        // Nur Aggregatoren als Beleg ("schwach": true in belege): sichtbar kennzeichnen
        const weak = bel.length > 0 && bel.every(k => src[k].schwach === true);
        // Unbestätigt oder Gerücht: der Ticketlink wird nicht als Kaufempfehlung hervorgehoben
        const vague = g.every(v => v.status === 'unb' || v.status === 'ger');
        const notes = [...new Set(g.map(v => v.hinweis).filter(Boolean))];
        const ss = [
          ...new Map(
            g
              .flatMap(sales)
              .filter(v => v.start.slice(0, 10) >= addDays(today, -7))
              .map(v => [(v.art || '') + v.start + (v.weg || ''), v])
          ).values()
        ];
        const when =
          g.length > 1
            ? `${g.length} Abende`
            : d
              ? (iso(e.datum_bis) ? drange(d, e.datum_bis) : dlong(d)) + (e.zeit ? ', ' + e.zeit + ' Uhr' : '')
              : e.datum && !/^\d{4}$/.test(e.datum)
                ? e.datum
                : jahr(e.datum) + ', Datum offen';
        const info = e.datum_info && !/^Datum offen$/.test(e.datum_info) ? ' (' + e.datum_info + ')' : '';
        const canIcs = g.some(v => v.status !== 'abg' && (iso(v.datum_iso) || sales(v).length));
        const stattN = g.filter(v => v.status !== 'abg').length;
        const cls = `ev${e.entfernung === 'in Berlin' ? ' near' : ''}${nw ? ' isnew' : ''}${allOff ? ' off' : ''}`,
          vt = `style="view-transition-name:ev-${ALL.indexOf(e)}"`,
          badge = `<span class="badge ${b[1]}" title="${esc(b[2])}">${esc(b[0])}<span class="sr">: ${esc(b[2])}</span></span>`;
        const body = `    ${e.festival || nw ? `<h3>${e.festival ? esc(e.festival) : ''}${nw ? ' <span class="nb">Neu</span>' : ''}</h3>` : ''}
    <div class="meta"><span class="when">${esc(when + (g.length > 1 ? '' : info))}</span>${noVenue ? ', Halle offen' : ', ' + esc(e.halle)}${!tks.length && !ss.length && !allOff ? ', kein Vorverkauf' : ''}${e.entfernung && e.entfernung !== 'in Berlin' ? `, <span class="km">${esc(e.entfernung)}</span>` : ''}</div>
    ${
      g.length > 1
        ? `<div class="dates">${g
            .map(v => {
              const t = `${esc(dlong(v.datum_iso))}${sts.length > 1 ? ` <i>${esc(sl(v)[0])}</i>` : ''}`;
              // Mehrere Abende: jeder lässt sich einzeln in den Kalender übernehmen
              return stattN > 1 && v.status !== 'abg'
                ? `<button type="button" class="ics" data-ics="${ALL.indexOf(v)}" data-einzeln title="Nur diesen Abend in den Kalender">${KAL}<span class="sr">Nur diesen Abend in den Kalender: </span>${t}</button>`
                : `<span class="${v.status === 'abg' ? 'x' : ''}">${t}</span>`;
            })
            .join('')}</div>`
        : ''
    }
    ${e.status === 'versch' && e.verschoben_von ? `<p class="note"><b>Ursprünglich:</b> ${dfmt(e.verschoben_von)}</p>` : ''}
    ${notes.map(n => `<p class="note">${esc(n)}</p>`).join('')}
    ${ss.length ? `<div class="sale">${ss.map(v => `<span class="${saleState(v)}">${saleTxt(v)}</span>`).join('')}</div>` : ''}
    ${tks.length || canIcs ? `<div class="links"><span>Tickets</span><div class="lx">${prim.map(t => (vague ? lk(t.url, `Bei ${t.name} ansehen`, 'tk un') : lk(t.url, t.name, 'tk'))).join('')}${rs.map(t => lk(t.url, t.name.replace(/\s*\(Wiederverkauf\)/i, ''), 'tk rs').replace('<span class="sr">', '<span class="sr">, Wiederverkauf')).join('')}${canIcs ? `<button class="ics" data-ics="${ALL.indexOf(e)}">${KAL}${stattN > 1 ? (stattN === 2 ? 'Beide' : `Alle ${stattN}`) + ' Abende in' : 'In'} den Kalender</button>` : ''}</div></div>` : ''}
    <div class="links src"><span>Quellen</span><div class="lx">${bel
      .slice(0, zeig)
      .map(k => qlk(src[k]))
      .join('')}${weak ? '<em class="weak">nur schwache Quelle</em>' : ''}${
      bel.length > zeig
        ? `<details class="mq"${auf('mq-' + ALL.indexOf(e))}><summary>${bel.length - zeig} weitere</summary><div class="lx">${bel
            .slice(zeig)
            .map(k => qlk(src[k]))
            .join('')}</div></details>`
        : ''
    }</div></div>`;
        if (isOpen(g)) {
          const y = jahr(e.datum);
          return `<details class="${cls} od" ${vt}${auf('od-' + ALL.indexOf(e))}><summary><span class="ol"><span class="c">${esc(e.stadt)}</span><span class="ln">${esc(e.land)}${y ? ', ' + y : ''}${nw ? ' <span class="nb">Neu</span>' : ''}</span></span>${badge}${CHEV}</summary><div class="od-b">${body}</div></details>`;
        }
        return `<article class="${cls}" ${vt} data-ev="${g.map(v => ALL.indexOf(v)).join(' ')}" tabindex="-1">
   <div class="cc">${calBox(g)}<div><div class="c">${esc(e.stadt)}</div><div class="ln">${esc(e.land)}</div></div>${badge}</div>
   <div>
${body}
   </div>
  </article>`;
      }
      function pastList() {
        const P = PAST.filter(e => !st.a || e.kuenstler === st.a).sort((a, b) => byDate(b, a));
        return P.length
          ? `<details class="past"${auf('vorbei')}><summary>Vorbei (${P.length})</summary><ul>${P.map(e => `<li>${dfmt(last(e) || e.geaendert || '')} · ${esc(A[e.kuenstler].name)}, ${esc(e.stadt)}${e.status === 'abg' ? ' (abgesagt)' : ''}</li>`).join('')}</ul></details>`
          : '';
      }
      function draw() {
        const f = document.activeElement,
          fa = f && f.matches('.ab') ? ['artists', 'a', f.dataset.a] : null;
        if (ohneT) {
          $('list').innerHTML = '';
          return;
        }
        controls();
        soonbox();
        if (fa)
          $(fa[0])
            .querySelector(`[data-${fa[1]}="${CSS.escape(fa[2])}"]`)
            ?.focus();
        const r = E.filter(passt).sort(byDate);
        $('n').textContent = countTxt(r.filter(e => e.status !== 'abg'));
        $('reset').hidden = !(st.a || st.land || st.s);
        if (!r.length) {
          const x = st.a && A[st.a];
          $('list').innerHTML =
            `<div class="empty"><b>${x && !cnt(st.a) ? esc(x.name) + ' hat gerade keine Termine in Europa.' : 'Keine Termine für diese Auswahl.'}</b>${x && !cnt(st.a) ? mehr() : `<p>Probier ein anderes Land${st.a ? ', eine andere Stufe oder alle Künstler' : ' oder eine andere Stufe'}.</p>`}<button data-reset>Alle Termine zeigen</button></div>` +
            pastList();
        } else {
          // Nach Künstler gruppiert: Künstler mit dem frühesten Termin zuerst, innerhalb nach Datum
          const by = Object.keys(A)
            .filter(k => r.some(e => e.kuenstler === k))
            .sort((a, b) =>
              byDate(
                r.find(e => e.kuenstler === a),
                r.find(e => e.kuenstler === b)
              )
            );
          const none = !st.a && !st.land && !st.s ? Object.keys(A).filter(k => !cnt(k)) : [];
          $('list').innerHTML =
            by
              .map(k => {
                const x = A[k],
                  g = r.filter(e => e.kuenstler === k),
                  G = groupRows(g),
                  open = G.filter(isOpen);
                return `<section><div class="land" style="--ac:${col(x.farbe)}"><h2><span class="dot" style="background:${col(x.farbe)}"></span>${esc(x.name)}</h2><span>${countTxt(g.filter(e => e.status !== 'abg'))}, ${esc(x.status)}</span></div>${st.a ? `<details class="info more"${matchMedia('(min-width: 701px)').matches ? ' open' : ''}><summary>Mehr zu ${esc(x.name)}</summary>${mehr()}</details>` : ''}${G.filter(
                  v => !isOpen(v)
                )
                  .map(row)
                  .join(
                    ''
                  )}${open.length ? `<h3 class="od-h">Noch ohne Datum</h3>${open.map(row).join('')}` : ''}</section>`;
              })
              .join('') +
            (none.length
              ? `<div class="none"><h2>Keine Termine in Europa gefunden</h2><ul>${none.map(k => `<li><span class="dot" style="background:${col(A[k].farbe)}"></span><button type="button" data-a="${esc(k)}">${esc(A[k].name)}</button></li>`).join('')}</ul></div>`
              : '') +
            pastList();
        }
        $('hint').innerHTML =
          `<dl>${(st.s ? [st.s] : ['fest', 'ang', 'unb', 'ger']).map(g => `<dt>${esc(FG[g][0])}</dt><dd>${esc(FG[g][1])}</dd>`).join('')}</dl>`;
        try {
          localStorage.setItem('kr-f', JSON.stringify(st));
        } catch (e) {}
      }

      // Unterseiten über den Anker in der Adresse: #termine (Start), #neu, #tipps, #portale, #quellen.
      // Ein Anker auf ein Element (z. B. #q-maluma, #vorschlag) öffnet die Unterseite, in der es steht.
      const VIEWS = ['termine', 'neu', 'tipps', 'portale', 'quellen'];
      const TITLES = {
        termine: 'Termine',
        neu: 'Was ist neu?',
        tipps: 'Tipps',
        portale: 'Ticketportale',
        quellen: 'Quellen'
      };
      let view = '';
      function focusView() {
        const h = document.querySelector(`[data-view="${view}"] .qh`) || $(view) || $('termine');
        h.tabIndex = -1;
        h.focus({ preventScroll: true });
      }
      // Am Handy ist die Künstlerleiste wischbar: den gewählten Künstler in die Mitte holen
      function inDieMitte() {
        const bar = $('artists'),
          b = bar.querySelector('[aria-pressed="true"]')?.getBoundingClientRect();
        if (b) bar.scrollLeft += b.left - (bar.clientWidth - b.width) / 2;
      }
      // Anfang der Terminliste zeigen und dort weiterlesen lassen
      function zurListe() {
        $('list').tabIndex = -1;
        $('list').focus({ preventScroll: true });
        $('list').scrollIntoView();
      }
      function route(nav) {
        let id = '';
        try {
          id = decodeURIComponent(location.hash.slice(1));
        } catch (e) {}
        let v = VIEWS.includes(id) ? id : '',
          t = null;
        if (!v && id) {
          t = document.getElementById(id);
          v = t?.closest('[data-view]')?.dataset.view || '';
          if (!v) t = null;
        }
        v = v || 'termine';
        const changed = v !== view;
        view = v;
        document.querySelectorAll('[data-view]').forEach(s => (s.hidden = s.dataset.view !== v));
        $('hero').hidden = v !== 'termine';
        $('artists-bar').hidden = $('filters').hidden = $('fmeta').hidden = ohneT || v !== 'termine';
        if (v !== 'termine') (($('hint').hidden = true), $('lg').setAttribute('aria-expanded', 'false'));
        document
          .querySelectorAll('#menu a')
          .forEach(a =>
            a.dataset.to === v ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')
          );
        document.querySelector('#menu [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        document.title = (v === 'termine' ? '' : TITLES[v] + ' · ') + 'Konzert-Radar';
        if (t) {
          const d = t.matches('details') ? t : t.querySelector('details.sd');
          if (d) d.open = true;
          t.scrollIntoView();
        } else if (nav ? changed : id && performance.getEntriesByType('navigation')[0]?.type === 'navigate')
          // Beim Öffnen mit #termine springt der Browser sonst hinter Menü und Ticket
          scrollTo(0, 0);
        if (changed && v === 'termine' && st.a) inDieMitte();
        if (nav && changed && !t) focusView();
      }
      // Filterwechsel mit View Transition, sonst sofort neu zeichnen
      const go = () =>
        document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches
          ? (t => (t.ready.catch(() => {}), t.finished.catch(() => {}), t.updateCallbackDone))(
              document.startViewTransition(draw)
            )
          : Promise.resolve(draw());
      // Nach dem Zurücksetzen bleibt der Fokus auf „Alle“ statt auf body
      const reset = () => {
        st = { a: '', land: '', s: '' };
        go().then(() => $('artists').querySelector('[data-a=""]')?.focus());
      };
      $('artists').addEventListener('click', e => {
        const b = e.target.closest('.ab');
        if (!b) return;
        st.a = b.dataset.a;
        go();
      });
      // Logo und Menüpunkt der offenen Unterseite: ganz nach oben statt hinter Ticket und Filter
      document.querySelector('.nav').addEventListener('click', e => {
        const a = e.target.closest('a[href^="#"]');
        if (!a || a.hash !== '#' + view || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        if (location.hash && location.hash !== a.hash) history.replaceState(null, '', a.hash);
        scrollTo(0, 0);
      });
      $('skip').addEventListener('click', e => {
        e.preventDefault();
        if (view === 'termine') zurListe();
        else (focusView(), document.activeElement.scrollIntoView());
      });
      $('tk-go').addEventListener('click', async () => {
        const i = ALL.indexOf(zumTermin),
          zeile = () => $('list').querySelector(`[data-ev~="${i}"]`);
        // Blendet ein Filter den Termin gerade aus, zuerst alle zeigen
        if (!zeile()) {
          st = { a: '', land: '', s: '' };
          await go();
        }
        zeile()?.focus({ preventScroll: true });
        zeile()?.scrollIntoView();
      });
      $('status').addEventListener('change', e => {
        st.s = e.target.value;
        go();
      });
      $('land').addEventListener('change', e => {
        st.land = e.target.value;
        go();
      });
      $('reset').addEventListener('click', reset);
      $('lg').addEventListener('click', () => {
        const o = $('hint').hidden;
        $('hint').hidden = !o;
        $('lg').setAttribute('aria-expanded', String(o));
      });
      $('list').addEventListener('click', e => {
        if (e.target.closest('[data-reset]')) reset();
        const n = e.target.closest('.none [data-a]');
        if (n) {
          st.a = n.dataset.a;
          go().then(() => (inDieMitte(), zurListe()));
        }
        const c = e.target.closest('[data-ics]');
        if (c) {
          const ev = ALL[+c.dataset.ics],
            k = hallKey(ev);
          ics(k && !('einzeln' in c.dataset) ? E.filter(v => hallKey(v) === k && v.status !== 'abg') : [ev]);
        }
      });
      addEventListener('claude:export', e =>
        e.detail.setRows(
          '#list',
          E.map(x => ({
            Künstler: A[x.kuenstler].name,
            Datum: iso(x.datum_iso)
              ? dfmt(x.datum_iso) + (iso(x.datum_bis) ? ' bis ' + dfmt(x.datum_bis) : '')
              : x.datum + ' (' + x.datum_info + ')',
            Stadt: x.stadt,
            Land: x.land,
            Halle: x.halle,
            Status: sl(x)[0],
            Vorverkauf: sales(x)
              .map(v => (v.art || 'Vorverkauf') + ' ' + v.start)
              .join('; '),
            Hinweis: x.hinweis,
            Belege: (x.belege || [])
              .filter(k => own(src, k) && https(src[k].url))
              .map(k => src[k].url)
              .join(' '),
            Tickets: x.tickets?.some(t => https(t.url))
              ? x.tickets
                  .filter(t => https(t.url))
                  .map(t => t.url)
                  .join(' ')
              : 'noch kein Verkauf'
          }))
        )
      );
      head();
      portale();
      suggest();
      changes();
      srcs();
      draw();
      route(false);
      fertig();
      addEventListener('hashchange', () => route(true));
    })
    .catch(err => {
      console.error('Konzert-Radar:', err, 'Lokal braucht die Seite einen Webserver: python3 -m http.server');
      kopfFehler('Die Daten konnten nicht geladen werden.');
      $('artists-bar').hidden = document.querySelector('.stand').hidden = true;
      fertig();
      $('list').innerHTML =
        '<div class="empty"><b>Die Daten konnten nicht geladen werden.</b><p>Bitte die Seite neu laden, sonst später noch einmal vorbeischauen.</p><button type="button" data-reload>Neu laden</button></div>';
    });
}
