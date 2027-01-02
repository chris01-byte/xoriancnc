import type { FaultyFile } from '../faults.ts';

/** „Stopp“, sein Weg zum Service und der Schutz danach. */
export const stopFaults: readonly FaultyFile[] = [
  {
    file: 'components/stop.tsx',
    tests: ['connection', 'guarded-page'],
    faults: [
      [
        'Stopp geht nicht, solange die Vorschau eine Maustaste hält',
        '    for (const name of names) window.addEventListener(name, pressOnArea, options);\n',
        '',
      ],
      ['Esc hält nicht an', "    window.addEventListener('keydown', pressEscape, true);\n", ''],
      [
        'Gehaltenes Esc hält immer wieder an',
        'isEscape(event) && !event.repeat',
        'isEscape(event)',
      ],
      ['Ein Druck daneben hält an', ' || !isInside(area, event)', ''],
      [
        'Drei Ereignisse eines Drucks zählen dreimal',
        'event.timeStamp - pressedAt < samePressMs || ',
        '',
      ],
      ['Nach dem Stopp setzt ein Druck daneben etwas in Gang', '      guardAfterStop();\n', ''],
      [
        'Niemand sagt, dass der Stopp unterwegs ist',
        '{isUnderway ? de.stop.underway : de.stop.key}',
        '{de.stop.key}',
      ],
    ],
  },
  {
    file: 'components/stop-button.tsx',
    tests: ['stop-button'],
    faults: [
      [
        'Stopp-Knopf ohne die Klasse, die ihn im Schutz bedienbar hält',
        "['stop-button', className]",
        '[className]',
      ],
      ['Stopp wirkt mit der Maus erst beim Loslassen', '      onMouseDown={press}\n', ''],
      [
        'Stopp wirkt mit dem Finger erst beim Loslassen',
        '        event.preventDefault();\n        press(event);\n',
        '        event.preventDefault();\n',
      ],
      [
        'Finger zählt beim Loslassen noch einmal als Maus',
        '        // Sonst meldet der Browser denselben Finger beim Loslassen noch einmal als Maustaste.\n        event.preventDefault();\n',
        '',
      ],
      [
        'Nur die linke Maustaste stoppt',
        'onMouseDown={press}',
        'onMouseDown={(event) => event.button === 0 && press(event)}',
      ],
      [
        'Nach einem Finger drückt die nächste Taste den alten Knopf',
        '    currentTarget.focus({ preventScroll: true });\n',
        '    void currentTarget;\n',
      ],
      ['Lange gehalten zählt zweimal', 'longestPressMs = 60_000', 'longestPressMs = 10_000'],
      [
        'Stopp mit einer Bedienhilfe geht nicht',
        'detail === 0 || timeStamp - pressedAt > longestPressMs',
        'timeStamp - pressedAt > longestPressMs',
      ],
      [
        'Klick ohne Druck zählt nie',
        'detail === 0 || timeStamp - pressedAt > longestPressMs',
        'detail === 0',
      ],
      [
        'Stopp geht zweimal hinaus',
        '        if (detail === 0 || timeStamp - pressedAt > longestPressMs) onStop();\n',
        '        void detail; void timeStamp; onStop();\n',
      ],
      [
        'Druck wird nach dem Klick nicht vergessen',
        '        pressedAt = Number.NEGATIVE_INFINITY;\n',
        '',
      ],
      [
        'Weiterer Finger geht verloren, während einer rollt',
        '        if (event.timeStamp - pressedAt > sameTouchMs) press(event);\n',
        '        void event;\n',
      ],
      [
        'Ein Finger zählt als Zeiger und als Berührung',
        '        if (event.timeStamp - pressedAt > sameTouchMs) press(event);\n',
        '        press(event);\n',
      ],
      ['Leertaste stoppt erst beim Loslassen', '        if (!event.repeat) onStop();\n', ''],
      [
        'Gehaltene Taste stoppt immer wieder',
        '        if (!event.repeat) onStop();\n',
        '        onStop();\n',
      ],
      [
        'Leertaste stoppt beim Loslassen noch einmal',
        '        // Sonst folgt beim Loslassen der Leertaste noch ein Klick.\n        event.preventDefault();\n',
        '',
      ],
      [
        'Leertaste klickt in Firefox beim Loslassen',
        "        if (event.key === ' ') event.preventDefault();\n",
        '        void event;\n',
      ],
      [
        'Jede Taste stoppt',
        "        if (event.key !== 'Enter' && event.key !== ' ') return;\n",
        '',
      ],
    ],
  },
  {
    file: 'state/escape.ts',
    tests: ['connection'],
    faults: [
      [
        'Esc nach einem angefangenen Akzent hält nicht an',
        "key === 'Escape' || code === 'Escape'",
        "key === 'Escape'",
      ],
    ],
  },
  {
    file: 'state/stop-courier.ts',
    tests: ['stop-courier', 'websocket-client'],
    faults: [
      [
        'Stopp wird nicht nachgeholt',
        '      void this.send(this.open, true).catch(() => undefined);\n',
        '',
      ],
      [
        'Nachgeholter Stopp sagt nicht, dass er derselbe ist',
        'this.send(this.open, true)',
        'this.send(this.open, false)',
      ],
      [
        'Nachgeholter Stopp bekommt eine neue Kennung',
        '      this.open.sentAt = this.options.now().steady;\n',
        '      this.open.sentAt = this.options.now().steady;\n      this.open.id = this.options.createId();\n',
      ],
      [
        'Nachgeholter Stopp gilt sofort als überfällig',
        '      this.open.sentAt = this.options.now().steady;\n',
        '',
      ],
      ['Bestätigung des Empfangs bleibt ohne Folge', '      this.open.isReceived = true;\n', ''],
      [
        'Fremde Bestätigung gilt als eigene',
        '    if (this.open?.id === id) {',
        '    if (this.open !== null) {',
      ],
      [
        'Angekommener Stopp heißt nach dem Abriss „nicht zugestellt“',
        'this.open === stop && !stop.isReceived',
        'this.open === stop',
      ],
      ['Fehlender Stillstand fällt nie auf', 'settlingMs : receiptMs)', 'Infinity : receiptMs)'],
      ['Langes Bremsen schlägt Alarm', 'settlingMs = 5000', 'settlingMs = 1000'],
      [
        'Fehlender Stillstand heißt „nicht zugestellt“',
        "isReceived ? 'unconfirmed' : 'undelivered'",
        "'undelivered'",
      ],
      [
        'Alter Stopp wird noch nach Stunden nachgeholt',
        'steady - requestedAt.steady < retryMs && ',
        '',
      ],
      [
        'Alter Stopp wird nach einem Standby nachgeholt',
        ' && wall - requestedAt.wall < retryMs',
        '',
      ],
      [
        'Ausbleibende Bestätigung bleibt unbemerkt',
        'settlingMs : receiptMs)',
        'settlingMs : Infinity)',
      ],
      [
        'Stopp danach nimmt das Ausschalten zurück',
        "action: isOpen && this.open?.action === 'machine.disable' ? this.open.action : action,",
        'action,',
      ],
      [
        'Abgelehnter Stopp bleibt unerwähnt',
        "          response.status === 'accepted'\n",
        "          response.id !== ''\n",
      ],
      ['Alte Antwort löscht den neuen Stopp', '        if (this.open !== stop) return;\n', ''],
      [
        'Alter Abbruch meldet den neuen Stopp',
        'this.open === stop && !stop.isReceived',
        '!stop.isReceived',
      ],
      [
        'Hinweis bleibt nach der Bestätigung stehen',
        '            ? null\n            : {',
        '            ? this.notice\n            : {',
      ],
      [
        'Hinweis nennt nach Stopp auch das Ausschalten nicht',
        'if (notice?.action !== action || notice.state !== state',
        'if (notice?.state !== state',
      ],
      ['Neu geladene Seite vergisst den Stopp', '    this.restore();\n', ''],
      [
        'Beantworteter Stopp bleibt gemerkt',
        '        this.keep(null);\n        this.show(\n',
        '        this.open = null;\n        this.show(\n',
      ],
      [
        'Gelesener Stopp bleibt gemerkt',
        '    this.keep(null);\n    this.show(null);\n',
        '    this.open = null;\n    this.show(null);\n',
      ],
      [
        'Ohne Speicher geht kein Stopp',
        '    } catch {\n      // Manche Browser erlauben',
        '    } catch (error) {\n      if (error !== null) throw error;\n      // Manche Browser erlauben',
      ],
      [
        'Verfallenes Ausschalten macht aus Stopp ein Ausschalten',
        'const isOpen = this.open !== null && this.isRecent(this.open);',
        'const isOpen = this.open !== null;',
      ],
      [
        'Erledigter Stopp bleibt gespeichert',
        '        if (this.open !== stop) return;\n        this.keep(null);',
        '        if (this.open !== stop) return;\n        this.open = null;',
      ],
      [
        'Neu geladene Seite holt auch uralte Stopps nach',
        'const requestedAt = { steady: now.steady - (now.wall - at), wall: at };',
        'const requestedAt = now;\n    void at;',
      ],
      [
        'Neu geladene Seite vergisst verfallene Stopps ungelesen',
        '    if (!this.open.isReceived) this.report(this.open);\n',
        '    if (!this.isRecent(this.open)) this.keep(null);\n    else if (!this.open.isReceived) this.report(this.open);\n',
      ],
      [
        'Neu geladene Seite zeigt den Hinweis erst nach einer Sekunde',
        '    if (!this.open.isReceived) this.report(this.open);\n',
        '',
      ],
      [
        'Neu geladene Seite nennt einen angekommenen Stopp „nicht bestätigt“',
        '    if (!this.open.isReceived) this.report(this.open);\n',
        '    this.report(this.open);\n',
      ],
      [
        'Neu geladene Seite nennt einen angekommenen Stopp „nicht zugestellt“',
        '      this.keep(this.open);\n',
        '',
      ],
      [
        'Niemand erfährt, dass ein Stopp unterwegs ist',
        'this.options.onUnderway(this.open !== null && this.notice === null);',
        'this.options.onUnderway(false);',
      ],
      [
        '„Hält an“ steht noch da, wenn der Stopp verloren ist',
        'this.open !== null && this.notice === null',
        'this.open !== null',
      ],
    ],
  },
  {
    file: 'components/stop-notice.tsx',
    tests: ['connection', 'press-guard'],
    faults: [
      [
        'Hinweis verspricht vor der Anmeldung zu viel',
        'needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying',
        'de.stopNotice.retrying',
      ],
      [
        'Hinter dem Hinweis zum Stopp liegt nichts geschützt',
        '  const surface = useCover<HTMLElement>();\n',
        '  const surface = undefined;\n',
      ],
      [
        '„Gelesen“ geht mitten im Hämmern',
        ' disabled={!isCalm} onClick={onDismiss}',
        ' onClick={onDismiss}',
      ],
      [
        '„Gelesen“ geht, wenn jemand langsam weiterdrückt',
        "useSettled(state, 'calmMs')",
        'useSettled(state)',
      ],
      [
        'Hinweis: „Gelesen“, obwohl er noch nachgeholt wird',
        '{retrying ? null : (\n        <TouchButton',
        '{retrying && false ? null : (\n        <TouchButton',
      ],
    ],
  },
  {
    file: 'state/press-guard.ts',
    tests: ['press-guard'],
    faults: [
      [
        'Schutz endet nie nach Loslassen außerhalb',
        "if (pointerType === 'mouse' && buttons === 0) this.held.delete(pointerId);",
        'void [buttons, pointerId, pointerType];',
      ],
      [
        'Schutz endet nie nach Verlassen des Fensters',
        "    window.addEventListener('blur', () => this.held.clear());\n",
        '',
      ],
      [
        'Vergessener Finger sperrt für immer',
        '      if (isPrimary) this.forget(pointerType); // Dann liegt kein früherer mehr auf.\n',
        '      void isPrimary;\n',
      ],
      ['Schutz bleibt für immer', '    delete document.body.dataset.guarded;\n', ''],
      [
        'Schutz ist in Wirklichkeit abgeschaltet (0 ms statt 700)',
        '  quietMs: 700,\n',
        '  quietMs: 0,\n',
      ],
      ['Schutz dauert in Wirklichkeit 10 s', '  quietMs: 700,\n', '  quietMs: 10_000,\n'],
      [
        'Nach einem Rollen mit dem Finger bleibt die Seite gesperrt',
        "    listen('pointercancel', release);\n",
        '',
      ],
      [
        'Hinweis am Ende der Sperre nie weg',
        '      delete document.body.dataset.guarded;\n',
        "      document.body.dataset.guarded = 'true';\n",
      ],
      [
        'Zwei Druckarten: Stift vergisst den Finger',
        'if (pointerType === type) this.held.delete(id);',
        "if (pointerType !== '' || type !== '') this.held.delete(id);",
      ],
      [
        'Schutz endet, während noch ein Finger liegt',
        ' && ![...this.held.values()].some(disturbs)',
        '',
      ],
      [
        'Schutz endet, während noch jemand hämmert',
        '      if (disturbs(press)) since = performance.now();\n',
        '',
      ],
      [
        'Loslassen zählt nicht als Druck',
        '      if (press !== undefined) for (const notice of this.waiting) notice(press);\n',
        '',
      ],
      [
        'Ein Finger, der schon lag, zählt nicht',
        'begun.has(press) || matters(press)',
        'matters(press)',
      ],
      [
        'Wer woanders weiterarbeitet, verlängert die Sperre',
        'place === undefined || place.width === 0 ? everywhere : place',
        'everywhere',
      ],
      [
        'Wer am Platz des Dialogs weiterdrückt, verlängert die Sperre nicht',
        '        ({ left, right, top, bottom }) => x >= left && x <= right && y >= top && y <= bottom,\n',
        '        ({ left }) => left === everywhere.left && (x > 1e9 || y > 1e9),\n',
      ],
      [
        'Verschwindet noch etwas, gilt der Schutz nur noch dort',
        '  places.push(place === undefined',
        '  places = [];\n  places.push(place === undefined',
      ],
      [
        'Ein früherer Schutz beendet den neuen vorzeitig',
        '  endGuard();\n  const place',
        '  const place',
      ],
      [
        'Kein Hinweis, warum ein Druck nichts bewirkt',
        "        document.body.dataset.guarded = 'pressed';\n",
        '',
      ],
      [
        'Hinweis erscheint auch bei „Stopp“',
        "document.body.dataset.guarded === 'true' && isLost",
        "document.body.dataset.guarded === 'true'",
      ],
      [
        'Ein zweiter Finger zählt nicht als gedrückt',
        '      this.held.set(pointerId, {',
        '      if (isPrimary) this.held.set(pointerId, {',
      ],
      [
        'Nach einer Lücke ist derselbe Inhalt sofort zu bestätigen',
        '      setSettled(null);\n',
        '',
      ],
      ['Alte Stellen gelten für immer', '      places = [];\n', ''],
      ['Beruhigt ist jemand schon nach 0,7 s', '  calmMs: 3000,\n', '  calmMs: 700,\n'],
      ['Ruhe dauert überall gleich lang', 'pressGuard[wait]', 'pressGuard.quietMs'],
      [
        'Von selbst Verschwundenes schützt nur 0,7 s',
        '  surpriseMs: 2000,\n',
        '  surpriseMs: 700,\n',
      ],
      ['Der längere Schutz bleibt für immer', "      guardWait = 'quietMs';\n", ''],
      [
        'Mit einer Taste Geschlossenes gilt als von selbst verschwunden',
        "['pointerdown', 'pointerup', 'keydown']",
        "['pointerdown', 'pointerup']",
      ],
      [
        'Nach langem Drücken Geschlossenes gilt als von selbst verschwunden',
        "['pointerdown', 'pointerup', 'keydown']",
        "['pointerdown', 'keydown']",
      ],
      [
        'Wer noch drückt, hat nichts getan',
        "['pointerdown', 'pointerup', 'keydown']",
        "['pointerup', 'keydown']",
      ],
      [
        'Auch ein Druck vor langer Zeit zählt als eigenes Tun',
        'const ownDoingMs = 500;',
        'const ownDoingMs = 5000;',
      ],
      [
        'Schutz: wer etwas von selbst Verschwundenes berührt hat, ist zu kurz geschützt',
        'closesItself || !presses',
        '!presses',
      ],
      [
        'Schutz: niemand unterscheidet, was von selbst verschwand',
        "  if (closesItself || !presses.hasJustActed()) guardWait = 'surpriseMs';\n",
        '',
      ],
      [
        'Schutz: jeder geschlossene Dialog sperrt die Seite 2 s',
        '  if (closesItself || !presses.hasJustActed()) guardWait',
        '  guardWait',
      ],
      [
        'Wechsel: schon nach 1 s zu bestätigen',
        '    }, pressGuard.surpriseMs - pressGuard.letGoMs);',
        '    }, 0);',
      ],
      [
        'Wechsel: wer weiter hält, bestätigt auch den nächsten',
        "        () => true,\n        'letGoMs',",
        "        () => false,\n        'letGoMs',",
      ],
      [
        'Wechsel: eine kurze Pause zwischen zwei Drücken genügt',
        "        'letGoMs',",
        "        'quietMs',",
      ],
      [
        'Loslassen: hält an, was erst zum Vorschein kam',
        '    if (isGone || stopsBefore',
        '    if (stopsBefore',
      ],
      [
        'Loslassen: hält an, was sich darübergelegt hat',
        '    if (isGone || stopsBefore.get(identifier)?.has(below) !== true) event',
        '    if (isGone) event',
      ],
      [
        'Loslassen: vom Rand des Nachbarknopfs aus hält nichts mehr an',
        '    const isGone = !(target as Node).isConnected;',
        '    const isGone = !(target as Node).contains(below);',
      ],
      [
        'Loslassen: mischt sich auch bei anderen Knöpfen ein',
        "?.closest('.stop-button');",
        "?.closest('button');",
      ],
      [
        'Loslassen: von einem verschwundenen Ziel hört niemand',
        "        target.addEventListener('touchend',",
        "        window.addEventListener('touchend',",
      ],
      [
        'Nach „Stopp“ löst eine Taste etwas aus',
        'if (body.dataset.guarded === undefined || !actingKeys.has(event.key)) return;',
        "if (body.dataset.guarded !== 'nie') return;",
      ],
      [
        'Nach „Stopp“ kann niemand weiterschreiben',
        '    if (isTyping(target, event.key)) return;\n',
        '',
      ],
      [
        'Nach „Stopp“ führt Enter die MDI-Zeile aus',
        "return isText && key !== 'Enter';",
        'return isText;',
      ],
      [
        'Im Kennwort fehlt ein Leerzeichen, und niemand sieht es',
        "['text', 'password'].includes(target.type)",
        "target.type === 'text'",
      ],
      [
        'Kurz nach „Stopp“ hält Enter auf „Stopp“ nicht an',
        "    if (target instanceof Element && target.closest('.stop-button') !== null) return;\n",
        '',
      ],
      [
        'Wer weiter auf Tasten drückt, verlängert den Schutz nicht',
        "      pointerType === 'key' ||\n",
        '',
      ],
      [
        'Eine verworfene Taste bleibt ohne Erklärung',
        "    body.dataset.guarded = 'pressed';\n",
        '',
      ],
      [
        'Wer nach „Stopp“ die Leertaste loslässt, drückt noch eine Taste',
        "    window.addEventListener('click', dropLateClick, true);\n",
        '',
      ],
      [
        '„Stopp“ nimmt mit der Tastatur keinen zweiten Druck an',
        "  if (event.target instanceof Element && event.target.closest('.stop-button') !== null) return;\n  event.preventDefault();",
        '  event.preventDefault();',
      ],
      [
        'Wer nach „Stopp“ danebendrückt, setzt bald etwas in Gang',
        '  guardPage(null, false);\n',
        "  guardPage(document.querySelector<HTMLElement>('.stop'), false);\n",
      ],
    ],
  },
  {
    file: 'components/touch-button.tsx',
    tests: ['touch-button'],
    faults: [
      [
        'Gehaltene Eingabetaste drückt den nächsten Knopf',
        '          event.preventDefault();\n',
        '',
      ],
    ],
  },
];
