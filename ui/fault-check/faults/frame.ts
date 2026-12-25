import type { FaultyFile } from '../faults.ts';

/** Der feste Rahmen und seine Gestaltung. */
export const frameFaults: readonly FaultyFile[] = [
  {
    file: 'app.tsx',
    tests: ['connection', 'messages', 'control-failure', 'frame'],
    faults: [
      [
        'Diagnose zeigt zu alte Werte',
        '                messages={state.messages}\n                status={visible}\n',
        '                messages={state.messages}\n                status={state.status}\n',
      ],
      ['Hinweis „nicht lesbar“ fehlt', '        <UnreadableNotice status={visible} />\n', ''],
      [
        'Spreizen auf dem Touchpad vergrößert',
        '  if (event.ctrlKey) event.preventDefault();\n',
        '  void event;\n',
      ],
      [
        'Das Mausrad rollt nicht mehr',
        '  if (event.ctrlKey) event.preventDefault();\n',
        '  event.preventDefault();\n',
      ],
      [
        'Anmeldung weiß nichts vom wartenden Stopp',
        '          isStopWaiting={state.stopNotice?.retrying === true}\n',
        '',
      ],
      [
        'Menü des Browsers verschluckt den nächsten Druck',
        '      onContextMenu={suppressMenu}\n',
        '',
      ],
      [
        'Auch in Textfeldern kein Menü mehr',
        "event.target.closest('input, textarea') !== null",
        'false',
      ],
      [
        'Werkzeugdialog ohne bereite Steuerung',
        'const pendingChange = machine?.pending?.[0];',
        'const pendingChange = state.status?.pending?.[0];',
      ],
      [
        'Anmeldung bleibt fest, auch wenn der Stopp verfallen ist',
        'isStopWaiting={state.stopNotice?.retrying === true}',
        'isStopWaiting={state.stopNotice !== null}',
      ],
      [
        'Anmeldung ohne Wahl, obwohl der Stopp längst verfallen ist',
        'isStopWaiting={state.stopNotice?.retrying === true}',
        'isStopWaiting={state.stopNotice !== null}',
      ],
      [
        'Wechsel: derselbe Dialog für zwei Wechsel',
        '            key={pendingChange.event_id}\n',
        '',
      ],
      [
        'Hinter einem Dialog lässt sich die Ansicht bedienen',
        '<div className="frame__body" inert={isBlocked}>',
        '<div className="frame__body">',
      ],
      [
        'Hinter einem Dialog lässt sich die Meldungszeile bedienen',
        '<div className="frame__info" inert={isBlocked}>',
        '<div className="frame__info">',
      ],
      [
        'Ohne Verbindung lässt sich die Seite weiter bedienen',
        'const isCovered = isLost || needsLogin;',
        'const isCovered = needsLogin;',
      ],
      [
        'Vor der Anmeldung lässt sich die Seite bedienen',
        'const isCovered = isLost || needsLogin;',
        'const isCovered = isLost;',
      ],
      [
        'Ein offener Dialog bleibt ohne Verbindung bedienbar',
        '<div className="frame__layer" inert={isCovered} ref={setLayer} />',
        '<div className="frame__layer" ref={setLayer} />',
      ],
      [
        'Beobachter bekommen ein „Stopp“, das nichts tut',
        '{isObserver || needsLogin ? (',
        '{needsLogin ? (',
      ],
      [
        'Vor der Anmeldung steht ein „Stopp“, das nichts tut',
        '{isObserver || needsLogin ? (',
        '{isObserver ? (',
      ],
      [
        '„Keine Verbindung“ erscheint nicht',
        ') : isLost ? (\n          <ConnectionLost measuredAt={state.measuredAt} />\n        ) : null}',
        ') : null}',
      ],
      [
        'Die Ansichten zeigen Platzhalter einer nicht bereiten Steuerung',
        'const machine = readyStatus(visible);',
        'const machine = visible;',
      ],
      [
        'Der Hinweis zur Steuerung zeigt zu alte Werte',
        '<ControlBanner readOnly={isObserver} sendCommand={sendCommand} status={visible} />',
        '<ControlBanner readOnly={isObserver} sendCommand={sendCommand} status={state.status} />',
      ],
      [
        'Beobachter bekommen den Werkzeugwechsel zum Bestätigen',
        '{isObserver || pendingChange === undefined ? null : (',
        '{pendingChange === undefined ? null : (',
      ],
      [
        'Die Meldungsliste kommt nach dem Werkzeugwechsel ungefragt wieder',
        '  if (showsMessages && pendingChange !== undefined) setShowsMessages(false);\n',
        '',
      ],
      [
        'Was in der offenen Liste steht, bleibt ungelesen',
        '    if (showsMessages && newest !== undefined) markRead(newest);\n',
        '',
      ],
      [
        'Meldungen gelten als gelesen, ohne dass jemand die Liste öffnet',
        'showsMessages && newest !== undefined',
        'newest !== undefined',
      ],
      [
        'Ein abgelehntes Kommando bleibt nach dem Lesen stehen',
        '    store.clearCommandError();\n',
        '',
      ],
      [
        'Konfiguration öffnet ohne Rückfrage',
        "      if (view === 'configuration' && configuration !== 'open') setConfiguration('asking');\n      else setActiveView(view);",
        '      setActiveView(view);',
      ],
      [
        'Werkzeugtabelle lädt nach dem Wiederverbinden nicht',
        'isOnline: isOnline && !isObserver',
        'isOnline: !isObserver',
      ],
      [
        'F2 wechselt die Ansicht hinter einem Dialog',
        'isBlocked={isBlocked} onChange',
        'isBlocked={false} onChange',
      ],
      [
        'Der Hinweis zum verlorenen Stopp erscheint nicht',
        '{state.stopNotice === null ? null : (',
        '{state.stopNotice !== undefined ? null : (',
      ],
    ],
  },
  {
    file: 'state/machine-view.ts',
    tests: ['frame'],
    faults: [
      [
        'Unlesbare Tätigkeit heißt „Bereit“',
        "if (activity === undefined) return 'unreadable';",
        "if (activity === undefined) return 'idle';",
      ],
      [
        '„Bereit“ trotz fehlender Referenz',
        "return activity === 'idle' && !isHomed ? 'not_homed' : activity;",
        'return activity;',
      ],
      [
        '„Bereit“, sobald eine Achse referenziert ist',
        'axes.every((axis) => homed[axis])',
        'axes.some((axis) => homed[axis])',
      ],
      [
        'Zustandsfeld: unlesbare Referenz gilt als referenziert',
        'homed !== undefined && axes.every',
        'homed === undefined || axes.every',
      ],
      [
        'Ohne Verbindung steht der letzte Zustand da',
        "  if (state.freshness === 'lost') return 'lost';\n",
        '',
      ],
      [
        'Vor der Anmeldung steht der letzte Zustand da',
        "  if (state.connection === 'login') return 'login';\n",
        '',
      ],
      ['Not-Aus sieht aus wie ein ruhiger Zustand', "  estop: 'danger',", "  estop: 'neutral',"],
      [
        'Niemand sagt, dass die Werte alt sind',
        "state.freshness === 'stale' && status !== null",
        "state.freshness === 'live' && status === null",
      ],
      [
        'Zustandsfeld nennt das Werkzeug nicht, das einzusetzen ist',
        '      return tool === 0 ? de.toolChange.emptySpindle : interpolate(de.toolChange.insert, { tool });\n',
        '      return null;\n',
      ],
      [
        'Zustandsfeld nennt auch referenzierte Achsen',
        'axes.filter((axis) => status?.homed?.[axis] !== true)',
        '[...axes]',
      ],
      ['Eine laufende Spindel heißt „aus“', "[direction === 'stopped' ? 'off' : 'on']", "['off']"],
      [
        'Warum die Steuerung fehlt, steht nicht da',
        '      return status?.link?.linuxcnc_failure?.cause ?? null;\n',
        '      return null;\n',
      ],
    ],
  },
  {
    file: 'state/messages.ts',
    tests: ['messages'],
    faults: [
      [
        'Eine Warnung verschwindet hinter der nächsten Meldung',
        "by('error') ?? by('warning') ?? messages[0] ?? null",
        'messages[0] ?? null',
      ],
      [
        'Ein Fehler steht hinter einer Warnung zurück',
        "by('error') ?? by('warning')",
        "by('warning') ?? by('error')",
      ],
      [
        'Fehlt die letzte gelesene, gelten alle als gelesen',
        'read < 0 ? messages : messages.slice(0, read)',
        'read < 0 ? [] : messages.slice(0, read)',
      ],
      [
        'Nach dem Neuladen ist alles wieder ungelesen',
        '      sessionStorage.setItem(readKey, eventId);\n',
        '',
      ],
    ],
  },
  {
    file: 'components/message-line.tsx',
    tests: ['messages'],
    faults: [
      [
        'Eine gelesene Warnung bleibt gelb',
        "data-severity={isUnread ? severity : 'info'}",
        'data-severity={severity}',
      ],
      [
        'Ein abgelehntes Kommando steht nirgends',
        '        {commandError !== null ? (\n',
        '        {commandError === undefined ? (\n',
      ],
      [
        'Niemand liest einen Fehler vor',
        "role={isUnread && severity === 'error' ? 'alert' : undefined}",
        'role={undefined}',
      ],
      [
        'Wie viele ungelesen sind, steht nicht da',
        '        {unread.length === 0\n',
        '        {unread.length >= 0\n',
      ],
    ],
  },
  {
    file: 'components/message-list.tsx',
    tests: ['messages'],
    faults: [
      [
        'Eine Lücke in den Meldungen steht nicht in der Liste',
        '            {afterGap ? <em>{de.event.gap}</em> : null}\n',
        '',
      ],
      [
        'Der Wortlaut von LinuxCNC fehlt',
        '              {event.original === undefined ? null : <small lang="en">{event.original}</small>}\n',
        '',
      ],
    ],
  },
  {
    file: 'components/navigation.tsx',
    tests: ['frame'],
    faults: [
      ['F5 lädt die Seite neu', '      event.preventDefault();\n', ''],
      [
        'F-Tasten wirken hinter einem Dialog',
        'if (!isBlocked && !event.repeat)',
        'if (!event.repeat)',
      ],
      [
        'Strg, Alt oder Umschalt mit einer F-Taste wechselt die Ansicht',
        'view === undefined || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey',
        'view === undefined',
      ],
    ],
  },
  {
    file: 'components/softkeys.tsx',
    tests: ['frame', 'setup-view'],
    faults: [
      ['Tasten rutschen an einen anderen Platz', '    style: { gridRow: slot },\n  };', '  };'],
      [
        'Was anhält, wirkt in der Tastenreihe erst beim Loslassen',
        '<StopButton {...shared} onStop={onStop} tone="default">',
        '<StopButton {...shared} onClick={onStop} onStop={() => undefined} tone="default">',
      ],
    ],
  },
  {
    file: 'components/program-bar.tsx',
    tests: ['frame'],
    faults: [
      [
        'Ein unlesbares Programm heißt „kein Programm“',
        'program === null ? de.common.unknown : (name ?? de.execute.noProgram)',
        'name ?? de.execute.noProgram',
      ],
      [
        'Einzelsatz steht nicht in der Kopfzeile',
        '      {single_block === true ? (\n',
        '      {single_block === undefined ? (\n',
      ],
      [
        'Eine unbekannte Restzeit heißt 0 s',
        'remaining_seconds == null ? de.common.unknown : formatDuration(remaining_seconds)',
        'formatDuration(remaining_seconds ?? 0)',
      ],
      [
        'Die Restzeit steht still, und niemand sagt es',
        'remaining_paused === true ? de.execute.remainingPaused : de.execute.remaining',
        'de.execute.remaining',
      ],
    ],
  },
  {
    file: 'components/position-panel.tsx',
    tests: ['frame'],
    faults: [
      [
        'Eine unlesbare Position heißt 0',
        'position === null ? de.common.unknown : position[axis].toFixed(3)',
        '(position?.[axis] ?? 0).toFixed(3)',
      ],
      [
        'Der Restweg fehlt',
        '            {de.dro.dtg} {formatPosition(rest, axis)}\n',
        '            {de.dro.dtg}\n',
      ],
      [
        'Istwerte beginnen mit Maschinenkoordinaten',
        "useState<(typeof modes)[number]>('work')",
        "useState<(typeof modes)[number]>('machine')",
      ],
      [
        'Eine unlesbare Referenz sieht aus wie eine gültige',
        '  if (homed === undefined) return <span />;\n',
        '  if (homed === undefined) return <span className="position__homed" data-homed />;\n',
      ],
    ],
  },
  {
    file: 'components/technology-panel.tsx',
    tests: ['frame'],
    faults: [
      [
        'Ein Regler ohne bekannte Stellung lässt sich bewegen',
        'disabled={isDisabled || value === null}',
        'disabled={isDisabled}',
      ],
      [
        'Regler lassen sich bewegen, obwohl es gesperrt ist',
        'disabled={isDisabled || value === null}',
        'disabled={value === null}',
      ],
      [
        'Ein gezogener Regler überflutet LinuxCNC',
        '      if (underway.current.has(target)) {\n',
        "      if (underway.current.has('rapid') && target === 'feed') {\n",
      ],
      [
        'Der Regler steht anders als der Wert, der gilt',
        '        if (later !== null) {\n          await send(later);\n        }\n',
        '',
      ],
      ['Eilgang lässt sich auf 200 % stellen', "target === 'rapid' ? 100 : 200", '200'],
      [
        'Eine alte Drehzahl sieht frisch aus',
        '      {stale ? <mark>{de.technology.stale}</mark> : null}\n',
        '',
      ],
      [
        'Niemand sagt, dass keine Längenkorrektur gilt',
        '          : de.technology.noLength}',
        "          : ''}",
      ],
      [
        'Eine unbekannte Drehzahl heißt 0',
        'rpm_actual === null ? de.common.unknown : formatWhole(rpm_actual)',
        'formatWhole(rpm_actual ?? 0)',
      ],
      [
        'Beobachter bekommen Regler',
        '      {readOnly ? null : (\n        <input',
        '      {readOnly === undefined ? null : (\n        <input',
      ],
    ],
  },
  {
    file: 'components/modes-panel.tsx',
    tests: ['frame'],
    faults: [
      ['G20 fällt nicht auf', '  G20: de.program.inches,\n', ''],
      ['G91 fällt nicht auf', '  G91: de.program.relative,\n', ''],
    ],
  },
  {
    file: 'components/choice.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Was gewählt ist, sieht aus wie alles andere',
        'aria-pressed={option === value}',
        'aria-pressed={false}',
      ],
      ['Eine gesperrte Wahl geht trotzdem', '          disabled={disabled}\n', ''],
    ],
  },
  {
    file: 'state/theme.ts',
    tests: ['theme'],
    faults: [
      [
        'Das gewählte Schema geht beim Neuladen verloren',
        '    localStorage.setItem(themeKey, theme);\n',
        '',
      ],
      [
        'Ein unbekannter Wert im Speicher macht dunkel',
        "stored === 'dark' ? 'dark' : 'light'",
        "stored === null ? 'light' : 'dark'",
      ],
    ],
  },
  {
    file: 'styles/tokens.css',
    tests: ['theme'],
    faults: [
      [
        'Graue Schrift ist hell kaum zu lesen',
        '  --color-text-muted: #4c5a62;',
        '  --color-text-muted: #8b979d;',
      ],
      [
        'Das Zustandsfeld „läuft“ ist dunkel kaum zu lesen',
        '  --color-running: #178040;',
        '  --color-running: #3fbf6c;',
      ],
    ],
  },
  {
    file: 'styles/base.css',
    tests: ['safety-styles'],
    faults: [
      ['Mit zwei Fingern lässt sich die Seite vergrößern', '  touch-action: pan-x pan-y;\n', ''],
      ['Herunterziehen lädt die Seite neu', '  overscroll-behavior: none;\n', ''],
      ['Die Seite selbst rollt', 'body {\n  overflow: hidden;\n', 'body {\n'],
    ],
  },
  {
    file: 'styles/frame.css',
    tests: ['safety-styles', 'guarded-page'],
    faults: [
      [
        'Nach „Stopp“ bleibt die Seite klickbar',
        'body[data-guarded] .frame * {\n  pointer-events: none;\n}',
        '',
      ],
      [
        'Nach „Stopp“ ist auch „Stopp“ gesperrt',
        'body[data-guarded] .frame :is(.stop-button, .stop-button *, .hold-button, .hold-button *) {\n  pointer-events: auto;\n}',
        '',
      ],
      [
        'Im Schutz gehen Drücke durch einen Dialog hindurch',
        'body[data-guarded] :is(.dialog-layer, .lost, .login, .stop-notice) {\n  pointer-events: auto;\n}',
        '',
      ],
      ['„Keine Verbindung“ liegt unter einem Dialog', '  z-index: 20;\n', '  z-index: 5;\n'],
      [
        'Der Hinweis zum Stopp liegt unter „Keine Verbindung“',
        '  z-index: 30;\n',
        '  z-index: 15;\n',
      ],
      [
        'Durch „Keine Verbindung“ scheinen alte Werte',
        '  overflow: auto;\n  background: var(--color-pane);\n',
        '  overflow: auto;\n',
      ],
      ['Alte Werte sehen aus wie neue', '  opacity: 0.4;\n', '  opacity: 1;\n'],
      ['Alte Istwerte bleiben schwarz', '    .positions output,\n', ''],
      [
        'Dialoge verdecken die Kopfzeile',
        '.stop-notice {\n  grid-area: 2 / 1;\n',
        '.stop-notice {\n  grid-area: 1 / 1 / 3 / 2;\n',
      ],
      [
        'Der Hinweis zur Sperre fängt Drücke ab',
        '  opacity: 0;\n  pointer-events: none;\n',
        '  opacity: 0;\n',
      ],
    ],
  },
  {
    file: 'styles/dialogs.css',
    tests: ['safety-styles'],
    faults: [
      [
        'Die Knöpfe eines Dialogs rollen aus dem Bild',
        '.dialog__actions {\n  position: sticky;\n  bottom: 0;\n',
        '.dialog__actions {\n',
      ],
      ['Niemand sieht, dass der Dialog weitergeht', '  container-type: scroll-state;\n', ''],
      ['Wechsel: der Knopf rutscht mit der Länge des Textes', '  align-self: end;\n', ''],
      ['Wechsel: der Dialog ist so hoch wie sein Text', '  height: min(540px, 100%);\n', ''],
      [
        'Wechsel: der Knopf rollt aus dem Bild',
        '.tool-change__confirm {\n  position: sticky;\n  bottom: 0;\n',
        '.tool-change__confirm {\n',
      ],
    ],
  },
  {
    file: 'styles/components.css',
    tests: ['safety-styles'],
    faults: [
      [
        'Auf „Stopp“ beginnt ein Wischen',
        '.stop-button {\n  touch-action: none;\n',
        '.stop-button {\n',
      ],
      [
        'Aus dem Halten wird ein Wischen',
        '  font-weight: 700;\n  touch-action: none;\n',
        '  font-weight: 700;\n',
      ],
    ],
  },
  {
    file: 'i18n/de.ts',
    tests: ['messages', 'hold-button'],
    faults: [
      ['Texte: ein Ablehnungsgrund ohne Text', '    wrong_tool:', '    wrong_tol:'],
      [
        'Halten: sagt nicht, wie lange loszulassen ist',
        "'1 Sekunde loslassen, dann neu halten'",
        "'Kurz loslassen, dann neu halten'",
      ],
    ],
  },
  {
    file: 'i18n/format.ts',
    tests: ['format'],
    faults: [
      [
        'Unterbrechung immer in Sekunden',
        '  if (seconds < 120) return interpolate(de.connectionLost.seconds',
        '  if (seconds >= 0) return interpolate(de.connectionLost.seconds',
      ],
    ],
  },
];
