import type { FaultyFile } from '../faults.ts';

/** Die Ansichten. */
export const viewFaults: readonly FaultyFile[] = [
  {
    file: 'views/setup-view.tsx',
    tests: ['setup-view', 'unavailable-functions'],
    faults: [
      [
        'Referenzfahrt beginnt ohne Rückfrage',
        'onPress={() => setHoming(true)}',
        "onPress={() => home('all')}",
      ],
      [
        'Nullpunkt setzen geht ohne Rückfrage',
        'onClick={() => setAxisToZero(axis)}',
        "onClick={() => send('wcs.zero_axis', { axis })}",
      ],
      [
        'Rückfrage nennt immer G54',
        'wcs: activeWcs?.toUpperCase() ?? de.common.unknown,',
        "wcs: 'G54',",
      ],
      [
        'Fahrtasten: Schritt und „Dauernd“ verwechselt',
        '      if (step !== null) makeStep(axis, direction);\n',
        '      if (step === null) makeStep(axis, direction);\n',
      ],
      [
        'Fahren ist nach der falschen Regel gesperrt',
        'step === null ? availability.jog : availability.step',
        'step === null ? availability.step : availability.jog',
      ],
      [
        'Schrittweite lässt sich wechseln, während jemand eine Taste hält',
        '            disabled={jog.isAnyActive}\n            label={de.setup.step}\n',
        '            label={de.setup.step}\n',
      ],
      [
        'Geschwindigkeit lässt sich wechseln, während jemand eine Taste hält',
        '            disabled={jog.isAnyActive}\n            label={de.setup.speed}\n',
        '            label={de.setup.speed}\n',
      ],
      [
        'Ausschalten wirkt erst beim Loslassen',
        "onStop={() => send('machine.disable', {})}",
        "onPress={() => send('machine.disable', {})}",
      ],
      [
        'Antasten öffnet, obwohl es gesperrt ist',
        "setProbing(isFunctionUnavailable(status, 'probe') ? 'locked' : 'open')",
        "setProbing('open')",
      ],
      [
        'Direkt unter „Stopp“ schaltet eine Taste ein',
        '          shape="play"\n          slot={8}\n',
        '          shape="play"\n          slot={2}\n',
      ],
    ],
  },
  {
    file: 'views/execute-view.tsx',
    tests: ['execute-view'],
    faults: [
      [
        'Startdialog bleibt über dem laufenden Programm',
        "  if (starting && program?.state === 'active') setStarting(false);\n",
        '',
      ],
      [
        'Unlesbarer Einzelsatz sieht aus wie „aus“',
        'isOn === undefined ? de.common.unknown : isOn ? de.common.on : de.common.off',
        'isOn ? de.common.on : de.common.off',
      ],
      [
        'Unlesbarer Einzelsatz lässt sich umschalten',
        'disabled={!canChange || isOn === undefined}',
        'disabled={!canChange}',
      ],
      ['Pause ist nie gesperrt', '            disabled={!availability.pause}\n', ''],
      [
        'Pause wirkt erst beim Loslassen',
        "onStop={() => send('program.pause', {})}",
        "onPress={() => send('program.pause', {})}",
      ],
      ['Fortsetzen ist nie gesperrt', '            disabled={!availability.resume}\n', ''],
      [
        'Start geht ohne Startdialog',
        'onPress={() => setStarting(true)}',
        "onPress={() => send('program.start', {})}",
      ],
      [
        'Die alte Bahn steht unter dem neuen Programm',
        'result !== undefined && result.key === key ? result : null',
        'result ?? null',
      ],
      [
        'Eine neu gerechnete Vorschau erscheint nicht',
        "`${checksum}:${status?.preview_revision ?? ''}`",
        '`${checksum}`',
      ],
    ],
  },
  {
    file: 'components/block-display.tsx',
    tests: ['execute-view', 'program-source'],
    faults: [
      [
        'Hervorgehoben ist der nächste Satz statt des laufenden',
        'number === activeLine || undefined',
        'number - 1 === activeLine || undefined',
      ],
    ],
  },
  {
    file: 'views/program-view.tsx',
    tests: ['program-view'],
    faults: [
      [
        'Überschreibt, was ein anderes Gerät inzwischen gespeichert hat',
        'stored !== null && stored !== expected && stored !== draft.text',
        'stored === undefined',
      ],
      [
        'Verwirft Änderungen ohne Rückfrage',
        "                if (draft.text === draft.original) edit(null);\n                else setAsking('discard');\n",
        '                edit(null);\n',
      ],
      [
        'Löscht ein Programm ohne Rückfrage',
        "onPress={() => setAsking('delete')}",
        'onPress={() => void remove(name!)}',
      ],
      [
        'Hebt in einem geänderten Original die falsche Zeile hervor',
        "isLoaded && loaded?.source !== 'changed' ? (loaded?.line ?? null) : null",
        'isLoaded ? (loaded?.line ?? null) : null',
      ],
      [
        'Hebt in einem anderen Programm eine Zeile hervor',
        "isLoaded && loaded?.source !== 'changed' ? (loaded?.line ?? null) : null",
        "loaded?.source !== 'changed' ? (loaded?.line ?? null) : null",
      ],
      [
        'Lädt während des Bearbeitens den alten Stand',
        'name === null || draft !== null || !availability.load',
        'name === null || !availability.load',
      ],
      [
        'Laden ist nie gesperrt',
        'name === null || draft !== null || !availability.load',
        'name === null || draft !== null',
      ],
      [
        'Ein zu großes Programm öffnet den Editor und hält die Seite an',
        '                if (isEditable(shown.text)) edit(',
        "                if (shown.text !== '') edit(",
      ],
      [
        'Von einem gelöschten Original fehlt der geladene Text',
        'showsLoaded ? api.readLoaded(signal) : api.read(name, signal)',
        'api.read(name, signal)',
      ],
    ],
  },
  {
    file: 'features/program/editable.ts',
    tests: ['program-view', 'program-source'],
    faults: [
      [
        'Viele kurze Zeilen lassen sich trotzdem bearbeiten',
        ' && countLines(text) <= mostEditableLines',
        '',
      ],
      [
        'Wenige lange Zeilen lassen sich trotzdem bearbeiten',
        'text.length <= mostEditableCharacters && ',
        '',
      ],
    ],
  },
  {
    file: 'features/program/mdi-panel.tsx',
    tests: ['program-view', 'mdi-history'],
    faults: [
      [
        'G20 steht nicht an der MDI-Eingabe',
        "gcodes?.includes('G20') === true",
        "gcodes?.includes('G20 ') === true",
      ],
      [
        'G91 steht nicht an der MDI-Eingabe',
        "gcodes?.includes('G91') === true",
        "gcodes?.includes('G91 ') === true",
      ],
      [
        'Eine MDI-Zeile geht hinaus, obwohl es gesperrt ist',
        'disabled={!canExecute || line.length === 0}',
        'disabled={line.length === 0}',
      ],
      [
        'Eine abgelehnte MDI-Zeile verschwindet',
        "        if (response.status === 'accepted') mdi.record(line);\n",
        '        mdi.record(line);\n',
      ],
    ],
  },
  {
    file: 'components/program-editor.tsx',
    tests: ['program-source', 'program-view'],
    faults: [
      [
        'Die Zeilennummern bleiben beim Rollen stehen',
        '            if (numbers.current !== null) numbers.current.scrollTop = scrollTop;\n',
        '',
      ],
      [
        'Die fehlerhafte Zeile kommt nicht ins Bild',
        '    if (faultyLine !== null && field.current !== null) showLine(field.current, faultyLine);\n',
        '',
      ],
      [
        'Die Zeilennummern sind um eins verschoben',
        '(_, index) => first + index + 1',
        '(_, index) => first + index',
      ],
      [
        'Weitersuchen findet immer nur das erste',
        'text.indexOf(search, area.selectionEnd)',
        'text.indexOf(search)',
      ],
      [
        '„Alle ersetzen“ ersetzt nur das erste',
        'text.split(search).join(replacement)',
        'text.replace(search, replacement)',
      ],
      ['Jede Taste zeichnet alle Zeilennummern neu', 'Math.min(drawnNumbers, count)', 'count'],
    ],
  },
  {
    file: 'components/program-source.tsx',
    tests: ['program-source'],
    faults: [
      [
        'Ein großes Programm steht ganz in der Seite und hält sie an',
        'lines.slice(first, first + drawnLines)',
        'lines.slice(first)',
      ],
      [
        'Hervorgehoben ist die falsche Zeile',
        'number === activeLine || undefined',
        'number - 1 === activeLine || undefined',
      ],
    ],
  },
  {
    file: 'components/source-notice.tsx',
    tests: ['program-view', 'start-dialog'],
    faults: [
      [
        'Niemand sagt, dass die Datei inzwischen eine andere ist',
        "  if (program.source === 'unchanged') return null;\n",
        "  if (program.source !== 'deleted') return null;\n",
      ],
    ],
  },
  {
    file: 'views/tools-view.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Anlegen löscht eine Werkzeugtabelle, die nicht geladen ist',
        "table !== null && isAllowed(status, 'tool.table.update')",
        "isAllowed(status, 'tool.table.update')",
      ],
      [
        'Löscht ein Werkzeug ohne Rückfrage',
        "onPress={() => setOpen('delete')}",
        'onPress={() => selected !== null && void remove(selected)}',
      ],
      [
        'Beim Ändern bleibt der alte Eintrag stehen',
        "open !== 'edit' || tool !== selected?.tool",
        'tool !== undefined',
      ],
      [
        'Welches Werkzeug steckt, steht nicht in der Liste',
        '                    {entry.tool === activeNumber ? <em>{de.tools.inSpindle}</em> : null}\n',
        '',
      ],
      [
        'Länge messen öffnet, obwohl es gesperrt ist',
        "  if (isFunctionUnavailable(status, 'probe')) return de.tools.measureLengthUnavailable;\n",
        '',
      ],
    ],
  },
  {
    file: 'features/tools/tool-editor.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Eine Länge lässt sich ohne Position übernehmen',
        '            disabled={workZ === undefined}\n',
        '',
      ],
      [
        'Eine offene Übernahme bleibt ohne Position stehen',
        'touchOff !== null && workZ !== undefined',
        'touchOff !== null',
      ],
      [
        'Übernommen wird Z von jetzt statt der Wert, der dort steht',
        'length_mm: String(touchOff)',
        'length_mm: String(workZ)',
      ],
      ['Ein Werkzeug ohne Durchmesser geht hinaus', '    diameter_mm > 0 &&\n', ''],
      ['Ein Komma ergibt keine Zahl', "text.replace(',', '.')", 'text'],
      [
        'Eine leere Länge heißt 0',
        "text.trim() === '' ? Number.NaN : Number(text.replace(',', '.'))",
        "Number(text.replace(',', '.'))",
      ],
      [
        'Warum das Speichern nicht ging, steht nicht da',
        '          {invalid || problem !== null ? (\n',
        '          {invalid ? (\n',
      ],
    ],
  },
  {
    file: 'state/use-tool-table.ts',
    tests: ['tools-view'],
    faults: [
      [
        'Eine neue Werkzeugtabelle wird nicht geladen',
        '[refresh, checksum, isOnline]',
        '[refresh, isOnline]',
      ],
      [
        'Ohne Verbindung fragt die Oberfläche nach der Tabelle',
        '    if (!isOnline) return undefined;\n',
        '',
      ],
    ],
  },
  {
    file: 'views/diagnostics-view.tsx',
    tests: ['diagnostics-view'],
    faults: [
      [
        'Die Rückmeldung vom Not-Aus steht verkehrt herum da',
        'io.estop_feedback ? free : triggered',
        'io.estop_feedback ? triggered : free',
      ],
      [
        '„Nicht überwacht“ sieht aus wie „in Ordnung“',
        "          isGood === null\n            ? 'unknown'",
        "          isGood === null\n            ? 'normal'",
      ],
      [
        'Zeigt Eingänge einer nicht bereiten Steuerung',
        'const machine = readyStatus(status);',
        'const machine = status;',
      ],
      [
        'Ein ausgelöster Endschalter fällt nicht auf',
        "!isActive ? 'normal' : name === 'home' ? 'notable' : 'fault'",
        "isActive ? 'normal' : 'normal'",
      ],
      [
        'Was sich nicht lesen lässt, fehlt ohne ein Wort',
        'value === undefined ? <p className="hint">{missing}</p> : children(value)',
        'value === undefined ? null : children(value)',
      ],
      ['Eine Störung des Umrichters steht ohne Nummer da', '`${code}: ${text}`', 'text'],
      [
        'Alte Werte des Umrichters sehen frisch aus',
        '      {isOld ? (\n',
        '      {isOld === undefined ? (\n',
      ],
    ],
  },
  {
    file: 'viz/preview-geometry.ts',
    tests: ['preview-geometry'],
    faults: [
      [
        'Vorschau: der laufende Pfad gilt als gefahren',
        '    completed: { start: 0, count: begin },\n',
        '    completed: { start: 0, count: next },\n',
      ],
      [
        'Vorschau: Eilgang und Vorschub vertauscht',
        'if (path.motion === motion) vertices',
        'if (path.motion !== motion) vertices',
      ],
      [
        'Vorschau: ein kleines Teil liegt außerhalb des Bilds',
        'Math.max(Math.hypot(maxX - minX, maxY - minY, maxZ - minZ) / 2, 1)',
        '1',
      ],
      [
        'Vorschau: das Gitter liegt neben glatten Koordinaten',
        'Math.round((from + to) / 2 / spacing) * spacing',
        '(from + to) / 2',
      ],
    ],
  },
];
