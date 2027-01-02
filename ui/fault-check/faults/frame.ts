import type { FaultyFile } from '../faults.ts';

/** Der feste Rahmen und seine Gestaltung. */
export const frameFaults: readonly FaultyFile[] = [
  {
    file: 'components/crash-guard.tsx',
    tests: ['crash-guard'],
    faults: [
      [
        'Zerbricht die Oberfläche, kommt sie nicht von selbst wieder',
        'this.timer = window.setTimeout(this.reload, reloadsAfterMs);',
        'this.timer = undefined;',
      ],
      [
        'Zerbricht die Oberfläche, steht nicht da, was die Maschine noch anhält',
        '        <p>{de.crash.stop}</p>\n',
        '',
      ],
    ],
  },
  {
    file: 'app.tsx',
    tests: ['connection', 'messages', 'control-failure', 'frame'],
    faults: [
      [
        'Nach „Strecke messen“ stehen weiter die Werte am Werkstück da',
        'onMeasure={shown.measureFrom}',
        "onMeasure={() => shown.choose('work')}",
      ],
      [
        'Nach dem Nullen zählt die Anzeige noch von einer anderen Stelle',
        "onZero={() => shown.choose('work')}",
        'onZero={() => undefined}',
      ],
      [
        'Profil: die offene Ansicht erfährt nicht, warum die Steuerung steht',
        'failure={visible?.link?.linuxcnc_failure?.cause ?? null}',
        'failure={null}',
      ],
      [
        'Profil: was nicht ging, kommt nicht in die Meldungszeile',
        'onAttempt={() => store.beginAttempt()}\n                onFailure={(message) => store.recordFailure(message)}',
        'onAttempt={() => store.beginAttempt()}\n                onFailure={() => undefined}',
      ],
      [
        'Programm: was erst in einer anderen Ansicht abgelehnt wird, kommt nicht in die Meldungszeile',
        'onDraft={setProgramDraft}\n                onFailure={(message) => store.recordFailure(message)}',
        'onDraft={setProgramDraft}\n                onFailure={() => undefined}',
      ],
      [
        'Profil: oben bleibt „ist offen“ stehen, auch wenn es längst gilt',
        'store.recordActivationError(message, open)',
        'store.recordActivationError(message)',
      ],
      [
        'Profil: dass es nicht aktiviert ist, kommt nicht in die Meldungszeile',
        'onNotActivated={(message, open) => store.recordActivationError(message, open)}',
        'onNotActivated={() => undefined}',
      ],
      [
        'Profil: dass der Service den Auftrag angenommen hat, erfährt die Meldungszeile nicht',
        'onAccepted={() => store.acceptActivation()}',
        'onAccepted={() => undefined}',
      ],
      [
        'Profil: ein neuer Versuch räumt den alten Fehlschlag nicht weg',
        'onAttempt={() => store.beginAttempt()}',
        'onAttempt={() => undefined}',
      ],
      [
        'Was in einem Profil geschrieben ist, überlebt keinen Wechsel der Ansicht',
        'draft={profileDraft}',
        'draft={null}',
      ],
      [
        'Im Netz nennt das Zustandsfeld Tasten, die es dort nicht gibt',
        'describeMachine(state, isObserver)',
        'describeMachine(state)',
      ],
      [
        'Auch an der Maschine rät die Tafel zum Neuladen, und „Stopp“ ist weg',
        'isFromNetwork={isNetworkPage()}',
        'isFromNetwork={true}',
      ],
      [
        'Ein Tablet erfährt nie, dass nach einem neuen Zertifikat nur Neuladen hilft',
        'isFromNetwork={isNetworkPage()}',
        'isFromNetwork={false}',
      ],
      [
        'Diagnose zeigt zu alte Werte',
        '                messages={state.messages}\n                status={visible}\n',
        '                messages={state.messages}\n                status={state.status}\n',
      ],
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
      ['Anmeldung weiß nichts vom wartenden Stopp', '            notice={stopNotice}\n', ''],
      [
        'Der Hinweis zum verlorenen Stopp liegt auf der Anmeldung',
        '{needsLogin ? null : stopNotice}',
        '{stopNotice}',
      ],
      [
        'Im Netz zeigt die Seite „Stopp“, bis der Service geantwortet hat',
        "isNetworkPage() ? 'observer' : 'operator'",
        "'operator'",
      ],
      [
        'Am Rechner fehlt „Stopp“, bis der Service geantwortet hat',
        "isNetworkPage() ? 'observer' : 'operator'",
        "'observer'",
      ],
      [
        'Menü des Browsers verschluckt den nächsten Druck',
        '(event) => event.preventDefault()}',
        '() => undefined}',
      ],
      [
        'Werkzeugdialog ohne bereite Steuerung',
        'const pendingChange = machine?.pending?.[0];',
        'const pendingChange = state.status?.pending?.[0];',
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
        'Im Netz steht da, nach der Anmeldung ließe sich anhalten',
        "needsLogin && state.login.method === 'access_key'",
        'needsLogin',
      ],
      ['„Keine Verbindung“ erscheint nicht', ') : isLost ? (', ') : isLost && needsLogin ? ('],
      [
        'Die Ansichten zeigen Platzhalter einer nicht bereiten Steuerung',
        'const machine = readyStatus(visible);',
        'const machine = visible;',
      ],
      [
        'Der Hinweis zur Steuerung zeigt zu alte Werte',
        '              sendCommand={sendCommand}\n              status={visible}\n            />\n            {isObserver ||',
        '              sendCommand={sendCommand}\n              status={state.status}\n            />\n            {isObserver ||',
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
        '    store.clearRejections();\n',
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
        'state.stopNotice === null ? null : (',
        'state.stopNotice !== undefined ? null : (',
      ],
      [
        'Eine gehaltene Eingabetaste wirkt immer wieder',
        "event.key === 'Enter' && event.repeat && !isWriting",
        "event.key === 'none'",
      ],
      [
        'Eine gehaltene Eingabetaste macht im Programmtext keine neuen Zeilen',
        ' && event.repeat && !isWriting',
        ' && event.repeat',
      ],
      [
        'Niemand hält dem Browser seine Tasten fern',
        "    window.addEventListener('keydown', keepFromBrowser, true);\n",
        '',
      ],
      ['Mit F1 bis F6 ist weg, was gerade in einem Feld steht', '      leaveTheField();\n', ''],
      [
        'Nach einem Neustart der Steuerung verdeckt ihr Ausfall jede Ablehnung',
        '              onRestart={readTheFailure}\n',
        '',
      ],
      [
        'Mit dem Neustart der Steuerung gilt jede Störung als gelesen',
        'if (newest !== undefined && isOnlyTheFailure(unread)) markRead(newest);',
        'if (newest !== undefined && unread.length >= 0) markRead(newest);',
      ],
    ],
  },
  {
    file: 'state/machine-view.ts',
    tests: ['frame'],
    faults: [
      [
        'Unlesbare Tätigkeit heißt „Bereit“',
        "  if (activity === undefined || link === undefined) return 'unreadable';\n",
        "  if (activity === undefined) return 'idle';\n",
      ],
      [
        '„Bereit“ trotz fehlender Referenz',
        "return axes.every((axis) => homed[axis]) ? 'idle' : 'not_homed';",
        "return 'idle';",
      ],
      [
        '„Bereit“, sobald eine Achse referenziert ist',
        'axes.every((axis) => homed[axis])',
        'axes.some((axis) => homed[axis])',
      ],
      [
        'Niemand sagt, dass die Maschine wegen eines Endschalters nicht angeht',
        "inside ?? (kind === 'off' ? onLimitText(status) : null);",
        'inside;',
      ],
      [
        'Zustandsfeld: unlesbare Referenz gilt als referenziert',
        "if (homed === undefined) return 'unknown_reference';",
        "if (homed === undefined) return 'idle';",
      ],
      [
        'Ohne Verbindung steht der letzte Zustand da',
        "  if (state.freshness === 'lost') return 'lost';\n",
        '',
      ],
      [
        'Wer zusieht, soll Tasten drücken, die er nicht hat',
        '(isObserver ? forObservers[kind] : undefined)',
        "(isObserver && kind === 'off' ? forObservers[kind] : undefined)",
      ],
      [
        'An der Maschine steht „nur an der Maschine“',
        '(isObserver ? forObservers[kind] : undefined)',
        'forObservers[kind]',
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
        "state.freshness === 'stale' && status === null",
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
      [
        'Eine eingeschaltete Spindel heißt ausgeschaltet',
        "de.spindleState[spindle.direction === 'stopped' ? 'off' : 'on']",
        'de.spindleState.off',
      ],
      [
        'Warum die Steuerung fehlt, steht nicht da',
        '      return status?.link?.linuxcnc_failure?.cause ?? null;\n',
        '      return null;\n',
      ],
      [
        'Ohne Angabe zur Verbindung heißt es „Bereit“',
        'activity === undefined || link === undefined',
        'activity === undefined',
      ],
      [
        'Zustandsfeld: unlesbare Referenz heißt „fehlt“',
        "if (homed === undefined) return 'unknown_reference';",
        "if (homed === undefined) return 'not_homed';",
      ],
      [
        'Eine auslaufende Spindel heißt „steht“',
        'spindle.at_rest === true ? atRest : turning',
        'spindle.at_rest === true ? turning : atRest',
      ],
      [
        'Eine ungemessene Spindel heißt „steht“',
        'spindle.at_rest === null ? unmeasured :',
        'spindle.at_rest === null ? atRest :',
      ],
      ['Nach dem Ausschalten sagt niemand, dass die Spindel noch ausläuft', '  off: true,\n', ''],
      ['Ohne Referenz sagt niemand, dass die Spindel noch ausläuft', '  not_homed: true,\n', ''],
      [
        'Was nicht zu lesen ist, steht nicht im Zustandsfeld',
        'kind in needsNoValues ? null : missingText(status)',
        'null as string | null',
      ],
      [
        'Fehlt ein Wert, sieht ein laufendes Programm aus wie eine Warnung',
        "missing !== null && tones[kind] === 'neutral'",
        'missing !== null',
      ],
      [
        'Fehlt ein Wert, sieht das Zustandsfeld aus wie immer',
        "missing !== null && tones[kind] === 'neutral' ? 'caution' : tones[kind]",
        'tones[kind]',
      ],
      [
        'Zustandsfeld zählt alles auf, bis es nicht mehr passt',
        'missing.length > mostNames',
        'missing.length > 99',
      ],
      [
        'Eine ungemessene Spindel gilt nach dem Ausschalten als drehend',
        'status?.spindle?.at_rest === false',
        'status?.spindle?.at_rest !== true',
      ],
      ['Nach dem Not-Aus sagt niemand, dass die Spindel noch ausläuft', '  estop: true,\n', ''],
      [
        'Nach einem Ausfall sagt niemand, dass die Spindel noch ausläuft',
        '  failed: true,\n  starting: true,\n  estop: true,\n',
        '  starting: true,\n  estop: true,\n',
      ],
      [
        'Beim Neustart sagt niemand, dass die Spindel noch ausläuft',
        '  starting: true,\n  estop: true,\n',
        '  estop: true,\n',
      ],
      [
        'Was nicht zu lesen ist, verdrängt die Warnung vor der Spindel',
        '        : isTurning\n',
        '        : isTurning && missing === null\n',
      ],
      [
        'Nach dem Not-Aus sagt niemand, dass die Spindel ungemessen ist',
        'status?.spindle?.at_rest === null ? de.spindleState.off.unmeasured : null;',
        'null as string | null;',
      ],
      [
        'Beim Joggen sagt niemand, dass die Spindel dreht',
        "    case 'jogging':\n    case 'moving':\n",
        "    case 'moving':\n",
      ],
      [
        'Bei der Referenzfahrt sagt niemand, dass die Spindel dreht',
        "    case 'homing':\n    case 'probing':\n",
        "    case 'probing':\n",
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
      [
        'Ein bloßer Hinweis verdrängt eine Ablehnung',
        "index < since ? event.severity !== 'info'",
        'index < since ? true',
      ],
      [
        'Eine alte Warnung verdrängt eine neue Ablehnung',
        "event.severity === 'error' && !isAboutAProfile",
        "event.severity !== 'info' && !isAboutAProfile",
      ],
      [
        'Eine Ablehnung verdeckt einen ungelesenen Fehler',
        "event.severity === 'error' && !isAboutAProfile",
        'false',
      ],
      [
        'Profil: eine alte Störung verdeckt, dass es nicht aktiviert ist',
        "event.severity === 'error' && !isAboutAProfile",
        "event.severity === 'error'",
      ],
      [
        'Ein Fehlschlag, der kein Kommando ist, heißt „Kommando abgelehnt“',
        '  return rejection.about === undefined\n',
        '  return rejection.id !== undefined\n',
      ],
      [
        'Eine ältere Ablehnung steht vor der neueren',
        'other.at.localeCompare(one.at)',
        'one.at.localeCompare(other.at)',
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
        'rejections.find((one) => !isOutrun(one, messages, unread)) ?? null',
        'null as Rejection | null',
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
      [
        'Eine alte Ablehnung verdeckt neue Störungen',
        'rejections.find((one) => !isOutrun(one, messages, unread)) ?? null',
        'rejections[0] ?? null',
      ],
      [
        'Eine Ablehnung nennt keine Zeit',
        '{ at: rejection.at, text: rejectionLine(rejection) }',
        "{ at: '', text: rejectionLine(rejection) }",
      ],
    ],
  },
  {
    file: 'components/message-list.tsx',
    tests: ['messages'],
    faults: [
      [
        'Eine Lücke in den Meldungen steht nicht in der Liste',
        '            {afterGap ? <em>{readOnly ? de.event.gapFromAfar : de.event.gap}</em> : null}\n',
        '',
      ],
      [
        'Wer nur zusieht, soll unter „Diagnose“ nachsehen',
        'readOnly ? de.event.gapFromAfar : de.event.gap',
        'de.event.gap',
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
        '    <StopButton {...shared} onStop={onStop} tone="default">\n      {content}\n    </StopButton>\n',
        '    <TouchButton {...shared} onClick={onStop}>\n      {content}\n    </TouchButton>\n',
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
    file: 'state/use-position-mode.ts',
    tests: ['frame'],
    faults: [
      [
        'Istwerte beginnen mit Maschinenkoordinaten',
        "useState<'work' | 'machine' | Distance>('work')",
        "useState<'work' | 'machine' | Distance>('machine')",
      ],
      [
        'Misst ein anderes Fenster, springt die Strecke hier auf seine Stelle',
        'const isThere = isSamePlace(chosen.from, measuredFrom);',
        'const isThere = measuredFrom !== null;',
      ],
      [
        'Ist die gemerkte Stelle weg, zeigen die Istwerte weiter eine Strecke',
        "if (!isThere && chosen.isThere) setChosen('work');",
        '',
      ],
      [
        'Eine beendete Strecke kommt wieder, sobald jemand von derselben Stelle aus misst',
        "if (!isThere && chosen.isThere) setChosen('work');",
        'if (!isThere && chosen.isThere) setChosen({ ...chosen, isThere });',
      ],
      [
        'Nach „Strecke messen“ zählen die Istwerte noch von der Stelle davor',
        'measureFrom: (from: Position) => setChosen({ from, isThere: false }),',
        'measureFrom: (from: Position) => setChosen({ from, isThere: true }),',
      ],
      [
        'Ein Verbindungsabriss beendet die Strecke',
        "if (typeof chosen !== 'string' && measuredFrom !== undefined) {\n    const isThere = isSamePlace(chosen.from, measuredFrom);",
        "if (typeof chosen !== 'string') {\n    const isThere = isSamePlace(chosen.from, measuredFrom ?? null);",
      ],
    ],
  },
  {
    file: 'components/position-panel.tsx',
    tests: ['frame'],
    faults: [
      [
        'Z steht da, als stimmte es, obwohl genullt ist mit einer anderen Länge',
        'doubt !== null ? (',
        'status === null && doubt !== null ? (',
      ],
      [
        'Neben einem Hinweis steht nicht mehr da, dass es nur der Simulator ist',
        'isTold ? de.dro.simulatedShort : de.dro.simulated',
        'isTold ? de.dro.title : de.dro.simulated',
      ],
      [
        'Auf einem kleinen Bildschirm verdeckt der Simulator den Hinweis',
        'const isTold = doubt !== null || isShifted ||',
        'const isTold = isShifted ||',
      ],
      [
        'Auch in Maschinenkoordinaten zweifelt die Anzeige am Nullpunkt',
        "mode === 'work' ? (status?.position?.z_doubt ?? null) : null",
        'status?.position?.z_doubt ?? null',
      ],
      [
        'Eine Strecke sieht aus wie eine Stelle am Werkstück',
        "mode === 'measured' ? (",
        "status === null && mode === 'measured' ? (",
      ],
      [
        'Eine Strecke steht zur Wahl, obwohl niemand misst',
        "isMeasuring || mode === 'measured' ?",
        'status !== null ?',
      ],
      [
        'Dass sich nur der Simulator bewegt, steht nirgends',
        "status?.link?.hostmot2 === 'sim'",
        'false',
      ],
      [
        'Auch eine echte Maschine heißt „Simulator“',
        "status?.link?.hostmot2 === 'sim'",
        'status !== null',
      ],
      [
        'Eine unlesbare Position heißt 0',
        'position === null ? de.common.unknown : formatPosition(position[axis])',
        'formatPosition(position?.[axis] ?? 0)',
      ],
      ['Der Restweg fehlt', '`${de.dro.dtg} ${textOf(rest, axis)}`', 'de.dro.dtg'],
      [
        'Dass alles verschoben ist, steht nirgends',
        "mode === 'work' && status?.position?.shifted === true",
        'false',
      ],
      [
        'Auch Maschinenkoordinaten heißen verschoben',
        "mode === 'work' && status?.position?.shifted === true",
        'status?.position?.shifted === true',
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
        'Neben T1 steht die Länge, mit der T2 genullt hat',
        'doubt?.tool === tool.number ? (',
        'doubt !== null ? (',
      ],
      [
        'Nach einem Neustart steht nur „kein Werkzeug“ da',
        '{tool.last_number ? (',
        '{tool.last_number && tool.confirmed ? (',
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
      ['Die Spindel lässt sich auf 0 % stellen', "target === 'spindle' ? 50 : 0", '0'],
      [
        'Eine alte Drehzahl sieht frisch aus',
        '{stale ? <mark>{de.technology.stale}</mark> : null}',
        '{void stale}',
      ],
      [
        'Niemand sagt, dass keine Längenkorrektur gilt',
        '    : de.technology.noLength;',
        "    : '';",
      ],
      [
        'Eine unbekannte Drehzahl heißt 0',
        'rpm_actual === null ? de.common.unknown : formatWhole(rpm_actual)',
        'formatWhole(rpm_actual ?? 0)',
      ],
      [
        'Beobachter bekommen Regler',
        '{readOnly ? null : (\n        <OverrideSlider',
        '{readOnly === undefined ? null : (\n        <OverrideSlider',
      ],
      [
        'Regler lassen sich bewegen, obwohl es gesperrt ist',
        'disabled={isDisabled}',
        'disabled={false}',
      ],
      [
        'Nach einem abgebrochenen Wechsel steht kein Zweifel am Werkzeug',
        '{doubtful.length === 0 ? null : (',
        '{doubtful.length < 99 ? null : (',
      ],
      [
        'Nach einem abgebrochenen Wechsel heißt eine leere Spindel „T0“',
        'number === 0 ? de.technology.empty',
        'number === -1 ? de.technology.empty',
      ],
      [
        'Von zwei abgebrochenen Wechseln steht nur einer da',
        'doubtful.join(de.technology.or)',
        'doubtful[0]!',
      ],
      [
        'Von mehreren Werkzeugen, die stecken können, steht nur eines da',
        'doubtful.join(de.technology.or)',
        'doubtful.slice(0, 1).join(de.technology.or)',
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
      ['Aus zwei Strichen wird auf dem Schirm einer', '  font-variant-ligatures: none;\n', ''],
      ['Die Seite selbst rollt', 'body {\n  overflow: hidden;\n', 'body {\n'],
      [
        'Ein gehaltenes „Stopp“ sieht gesperrt aus',
        '.touch-button--danger:active:not(:disabled) {\n  background-color: var(--color-danger-edge);',
        '.touch-button--danger:active:not(:disabled) {\n  background-color: var(--color-line);',
      ],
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
        '  :is(.stop-button, .stop-button *, .dialog .hold-button, .dialog .hold-button *) {',
        '  :is(.dialog .hold-button, .dialog .hold-button *) {',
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
      [
        '„Fortsetzen“ lässt sich auch während des Schutzes halten',
        '.dialog .hold-button, .dialog .hold-button *)',
        '.hold-button, .hold-button *)',
      ],
      [
        'Der Hinweis zum Stopp liegt auf „Maschine ausschalten“',
        '  margin-right: calc(var(--keys-width) + var(--gap));\n',
        '',
      ],
    ],
  },
  {
    file: 'styles/dialogs.css',
    tests: ['safety-styles'],
    faults: [
      ['Tasten des unteren Dialogs scheinen durch den oberen', '  isolation: isolate;\n', ''],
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
      ['Die PIN steht lesbar da', '  -webkit-text-security: disc;\n', ''],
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
      [
        'Der ganze Regler nimmt den Finger an, nicht nur sein Griff',
        '  opacity: 0;\n  pointer-events: none;\n}\n\n.slider:has',
        '  opacity: 0;\n}\n\n.slider:has',
      ],
      [
        'Der Griff eines Reglers schluckt das Wischen',
        '  touch-action: pan-y;\n',
        '  touch-action: none;\n',
      ],
    ],
  },
  {
    file: 'i18n/de.ts',
    tests: [
      'messages',
      'protocol',
      'hold-button',
      'setup-view',
      'diagnostics-view',
      'tools-view',
      'access-dialog',
      'mdi-history',
      'program-view',
      'frame',
    ],
    faults: [
      ['Texte: ein Ablehnungsgrund ohne Text', '    wrong_tool:', '    wrong_tol:'],
      [
        'Der Schirm sagt nicht, warum etwas abgelehnt ist',
        "message && reason !== 'control_failed'",
        "message && reason === 'not_executed'",
      ],
      [
        'Ist die Steuerung ausgefallen, steht die Ursache vor dem, was zu tun ist',
        "message && reason !== 'control_failed'",
        'message',
      ],
      [
        'Halten: sagt nicht, wie lange loszulassen ist',
        "'1 Sekunde loslassen, dann neu halten'",
        "'Kurz loslassen, dann neu halten'",
      ],
      [
        'Auf der Taste, die nach plus fährt, steht „X−“',
        "jogShort: { plus: '{axis}+', minus: '{axis}−' },",
        "jogShort: { plus: '{axis}−', minus: '{axis}+' },",
      ],
      [
        'Ein ausgelöster Schalter heißt „frei“',
        "free: 'frei',\n    triggered: 'ausgelöst',",
        "free: 'ausgelöst',\n    triggered: 'frei',",
      ],
      [
        'Texte: „Maschine ausschalten“ schaltet ein',
        "enable: 'Maschine einschalten',\n    disable: 'Maschine ausschalten',",
        "enable: 'Maschine ausschalten',\n    disable: 'Maschine einschalten',",
      ],
      [
        'Texte: „je Druck“ steht an „Dauernd“',
        "perPress: 'je Druck',\n    whileHeld: 'solange gehalten',",
        "perPress: 'solange gehalten',\n    whileHeld: 'je Druck',",
      ],
      [
        'Texte: Felder für Länge und Durchmesser vertauscht',
        "length: 'Länge (mm)',\n    diameter: 'Durchmesser (mm)',",
        "length: 'Durchmesser (mm)',\n    diameter: 'Länge (mm)',",
      ],
      [
        'Texte: Eine offene Not-Aus-Kette heißt „geschlossen“',
        "good: 'geschlossen', bad: 'offen'",
        "good: 'offen', bad: 'geschlossen'",
      ],
      [
        'Texte: Was nicht referenziert ist, heißt „referenziert“',
        "homed: 'referenziert',\n    notHomed: 'nicht referenziert',",
        "homed: 'nicht referenziert',\n    notHomed: 'referenziert',",
      ],
      [
        'Texte: Ein abgebrochenes Programm heißt „Fertig“',
        "finished: 'Fertig',\n    aborted: 'Abgebrochen',",
        "finished: 'Abgebrochen',\n    aborted: 'Fertig',",
      ],
      [
        'Texte: „Vorschub“ steht am Regler der Spindel',
        "feed: 'Vorschub',\n    feedUnit: 'mm/min',\n    rapid: 'Eilgang',\n    spindle: 'Spindel',",
        "feed: 'Spindel',\n    feedUnit: 'mm/min',\n    rapid: 'Eilgang',\n    spindle: 'Vorschub',",
      ],
      [
        'Texte: Im Netz klingt die Anmeldung nach Bedienen',
        'Dieses Gerät kann zusehen. Bedienen und anhalten geht nur an der Maschine.',
        'Dieses Gerät kann zusehen und anhalten.',
      ],
      [
        'Texte: G91 heißt „ab dem Nullpunkt“',
        'zählen ab der jetzigen Position.',
        'zählen ab dem Nullpunkt.',
      ],
    ],
  },
  {
    file: 'i18n/format.ts',
    tests: ['format'],
    faults: [
      ['Ein Komma ergibt keine Zahl', ".replace(',', '.')", ''],
      ['Ein kopiertes Minus ergibt keine Zahl', ".replace(/^[−–]/, '-')", ''],
      ['Ein leeres Feld heißt 0', "number === '' ? Number.NaN : Number(number)", 'Number(number)'],
      [
        'Unterbrechung immer in Sekunden',
        '  if (seconds < 120) return interpolate(de.connectionLost.seconds',
        '  if (seconds >= 0) return interpolate(de.connectionLost.seconds',
      ],
      [
        'Eine Achse steht bei „-0.000“',
        '(Math.round(value * 1000) / 1000 + 0).toFixed(3)',
        'value.toFixed(3)',
      ],
      [
        '„0.125“ heißt angeblich zweierlei',
        '/^[-−–]?[1-9]\\d{0,2}\\.\\d{3}$/',
        '/^[-−–]?\\d{1,3}\\.\\d{3}$/',
      ],
    ],
  },
  {
    file: 'state/browser-keys.ts',
    tests: ['browser-keys', 'frame'],
    faults: [
      ['Der Browser bekommt jede Taste', '  if (isUnwanted) event.preventDefault();\n', ''],
      [
        'F7 legt eine Frage des Browsers über „Stopp“',
        '/^f\\d+$/.test(key)',
        '/^f[1-6]$/.test(key)',
      ],
      [
        'Strg+F legt die Suche über „Stopp“',
        '((ctrlKey || metaKey) &&\n      (!usefulShortcuts.has(key) || (shiftKey && uselessWithShift.has(key))))',
        'false',
      ],
      [
        'Strg+Umschalt+C öffnet die Werkzeuge des Browsers',
        ' || (shiftKey && uselessWithShift.has(key))',
        '',
      ],
      [
        'Alt+Pfeil verlässt die Seite',
        '(altKey && /^([a-z0-9]|arrow(left|right)|home)$/.test(key))',
        '(altKey && /^[a-z0-9]$/.test(key))',
      ],
      ['Kopieren und Einfügen gehen nicht mehr', "'a', 'c', 'v', 'x', 'y', 'z', ", ''],
      [
        'Eckige Klammern lassen sich nicht mehr schreiben',
        "event.getModifierState('AltGraph') || (ctrlKey && altKey)",
        'false',
      ],
      [
        'Alt+Buchstabe öffnet ein Menü des Browsers',
        '/^([a-z0-9]|arrow(left|right)|home)$/',
        '/^(arrow(left|right)|home)$/',
      ],
      [
        'Umschalt+Esc öffnet den Taskmanager des Browsers',
        "(shiftKey && key === 'escape')",
        'false',
      ],
    ],
  },
];
