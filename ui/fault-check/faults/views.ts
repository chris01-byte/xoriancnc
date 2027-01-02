import type { FaultyFile } from '../faults.ts';

/** Die Ansichten. */
export const viewFaults: readonly FaultyFile[] = [
  {
    file: 'views/setup-view.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Der Nullpunkt entsteht im geltenden System statt im gewählten',
        "send('wcs.zero_axis', { ...zero });",
        "send('wcs.zero_axis', { ...zero, wcs: activeWcs });",
      ],
      [
        'Nullen geht nach der Rückfrage, auch wenn es nicht mehr darf',
        'canZero={availability.wcs}',
        'canZero',
      ],
      [
        'Zurücknehmen geht, auch wenn es nicht darf',
        'canTakeBack={availability.wcs}',
        'canTakeBack',
      ],
      [
        'Die Istwerte zeigen eine Strecke, die niemand misst',
        'if (isPosition(data)) onMeasure?.(data);',
        'onMeasure?.(isPosition(data) ? data : { x: 0, y: 0, z: 0 });',
      ],
      [
        'Im Dialog zum Nullen merkt niemand, dass die Achse woanders steht',
        'at={status?.position?.machine[axisToZero]}',
        'at={undefined}',
      ],
      [
        'Referenzfahrt beginnt ohne Rückfrage',
        'onPress={() => setHoming(true)}',
        "onPress={() => home({ atMark: [], onSwitch: [], target: 'all', untouched: [] })}",
      ],
      [
        'Nullpunkt setzen geht ohne Rückfrage',
        'onClick={() => setAxisToZero(axis)}',
        "onClick={() => send('wcs.zero_axis', { axis })}",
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
        '              disabled={jog.isAnyActive}\n              label={de.setup.step}\n',
        '              label={de.setup.step}\n',
      ],
      [
        'Geschwindigkeit lässt sich wechseln, während jemand eine Taste hält',
        '              disabled={jog.isAnyActive}\n              label={de.setup.speed}\n',
        '              label={de.setup.speed}\n',
      ],
      [
        'Ausschalten wirkt erst beim Loslassen',
        "onStop={() => send('machine.disable', {})}",
        "onPress={() => send('machine.disable', {})}",
      ],
      [
        'Direkt unter „Stopp“ schaltet eine Taste ein',
        '          shape="play"\n          slot={8}\n',
        '          shape="play"\n          slot={2}\n',
      ],
      [
        'Referenzfahrt sagt dem Service nicht, wo jemand nachgesehen hat',
        'onSwitch.length === 0 ? {}',
        'onSwitch.length < 9 ? {}',
      ],
      [
        'Referenzfahrt sagt dem Service nicht, welche Achse an ihrer Marke steht',
        'atMark.length === 0 ? {}',
        'atMark.length < 9 ? {}',
      ],
      [
        'Vom Endschalter weg: fährt immer nach plus',
        "send('axis.leave_limit', { axis, direction })",
        "send('axis.leave_limit', { axis, direction: 'plus' })",
      ],
      [
        'Vom Endschalter weg: die Taste geht auch mitten in einer Fahrt',
        'disabled={!availability.leaveLimit || isInside}',
        'disabled={isInside}',
      ],
      [
        'Niemand sagt, warum ohne Referenz nichts fährt',
        '  if (needsHoming) return <mark>{de.setup.homeFirst}</mark>;\n',
        '',
      ],
      [
        'Niemand sagt, dass die Tasten der Tastatur fahren',
        'keys ? <mark data-tone="action">{de.setup.keyJogHint}</mark> : null',
        'null',
      ],
    ],
  },
  {
    file: 'views/execute-view.tsx',
    tests: ['execute-view'],
    faults: [
      [
        'Startdialog bleibt über dem laufenden Programm',
        "  if (starting !== null && program?.state === 'active') setStarting(null);\n",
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
      [
        'Fortsetzen ist nie gesperrt',
        'disabled={!availability.resume || isResuming}',
        'disabled={isResuming}',
      ],
      [
        'Start geht ohne Startdialog',
        "onPress={() => setStarting('program')}",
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
      [
        'Zum Fortsetzen genügt ein Antippen',
        'onHeld={() => void resume()}',
        'onPress={() => void resume()}',
      ],
      [
        '„Fortsetzen“ geht ein zweites Mal hinaus, bevor die Antwort kommt',
        'disabled={!availability.resume || isResuming}',
        'disabled={!availability.resume}',
      ],
      [
        'Nach dem Halten sagt niemand, dass es weitergeht',
        'detail={isResuming ? de.execute.resuming : undefined}',
        'detail={undefined}',
      ],
      ['Nach einem Fehler lässt sich nie mehr fortsetzen', '      setResuming(false);\n', ''],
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
        'setOverwriting({ name: target, version });',
        'void save(target, version);',
      ],
      [
        'Verwirft Änderungen ohne Rückfrage',
        "                if (draft.text === draft.original) edit(null);\n                else setAsking('discard');\n",
        '                edit(null);\n',
      ],
      [
        'Löscht ein Programm ohne Rückfrage',
        'setDoomed({ name, version: (shown ?? unreadable)?.version ?? null });',
        'void remove({ name, version: (shown ?? unreadable)?.version ?? null });',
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
        'const reading = showsLoaded\n',
        'const reading = false\n',
      ],
      [
        'Ein altes Prüfergebnis steht über geändertem Text',
        'latestCheck !== null && latestCheck.checked === draft?.text ? latestCheck : null',
        'latestCheck',
      ],
      [
        'Beim Speichern geht verloren, was jemand weitertippt',
        'latest.text === saved ? null :',
        "latest.text !== '' ? null :",
      ],
      [
        'Der eigene gespeicherte Stand gilt als fremde Änderung',
        'text: latest.text, version }',
        'text: latest.text, version: latest.version }',
      ],
      [
        'Nach dem Speichern verwirft er ohne Frage, was nirgends mehr steht',
        'original: saved, text: latest.text',
        'original: latest.original, text: latest.text',
      ],
      [
        'Ein spätes Hochladen tauscht das gewählte Programm aus',
        'if (isSame || current.name === file.name) select(file.name);',
        'select(file.name);',
      ],
      [
        'Ein spätes Hochladen tauscht das Programm aus, das jemand bearbeitet',
        'current.draft === null && current.name === name',
        'current.draft !== null || current.name === name',
      ],
      [
        'Ein spätes Speichern tauscht das Programm aus, das jemand bearbeitet',
        '        if (latest?.name !== draft.name) return latest;\n',
        '        if (latest === null) return latest;\n',
      ],
      [
        'Ein spätes Speichern fragt, ob ein anderes Programm zu überschreiben ist',
        '} else if (present.current.draft?.name === draft.name) {',
        '} else {',
      ],
      [
        'Ein spätes Speichern verwirft, was jemand nach dem Wechsel der Ansicht tippt',
        '      onDraft((latest) => {\n',
        '      onDraft(() => {\n        const latest = current.draft;\n',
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
        'const canSend = canExecute && ',
        'const canSend = ',
      ],
      [
        'Die Eingabetaste führt aus, was gesperrt ist',
        '    if (canSend) mdi.execute();\n',
        '    mdi.execute();\n',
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
        'Welches Werkzeug steckt, steht nicht in der Liste',
        '  if (number === tool?.number) return <em>{de.tools.inSpindle}</em>;\n',
        '',
      ],
      [
        'Nach einem Neustart heißt es, das Werkzeug stecke noch',
        'return number === tool?.last_number ? <em data-doubtful>{de.tools.lastInSpindle}</em> : null;',
        'return number === tool?.last_number ? <em>{de.tools.inSpindle}</em> : null;',
      ],
      [
        'Gespeichert wird gegen die neueste Tabelle statt gegen die gesehene',
        'await replace(next, dialog.table)',
        'await replace(next, table ?? dialog.table)',
      ],
      [
        'Nach einer Absage bleibt das Speichern gesperrt',
        'setSaving((now) => (now === dialog.id ? null : now));',
        '',
      ],
      [
        'Solange ein Werkzeug gespeichert wird, ist auch der nächste Dialog gesperrt',
        'entry={open.entry}\n          isSaving={saving === open.id}',
        'entry={open.entry}\n          isSaving={saving !== null}',
      ],
      [
        'Ein Werkzeug kommt zu den Einträgen von jetzt statt zu denen, die er sah',
        '[...othersThan(dialog.entry, dialog), entry]',
        '[...othersThan(dialog.entry, { ...dialog, table }), entry]',
      ],
      [
        'Mit welcher Länge LinuxCNC rechnet, steht nicht in der Tabelle',
        'inForce={deviating.find(({ tool }) => tool === entry.tool)?.length_mm}',
        'inForce={undefined}',
      ],
      [
        'Dass LinuxCNC anders rechnet, sagt niemand',
        '{deviating.length === 0 ? null : (',
        '{deviating.length >= 0 ? null : (',
      ],
      [
        'Werkzeugtabelle: Länge und Durchmesser vertauscht',
        'value={entry.diameter_mm}',
        'value={entry.length_mm}',
      ],
      ['Niemand sagt, warum ein Werkzeug nicht gespeichert ist', '    setProblem(why);\n', ''],
      [
        'Ein spätes Speichern schließt den Dialog zu einem anderen Werkzeug',
        '    if (dialog.id !== dialogs.current) return false;\n',
        '',
      ],
      [
        'Das abgelehnte Speichern schließt den Dialog',
        '    if (why === null) close(dialog);\n',
        '    close(dialog);\n',
      ],
      [
        'Eine Länge lässt sich ohne Bezugshöhe übernehmen',
        '  if (status?.length_reference === null) return de.tools.noHeight;\n',
        '',
      ],
      [
        'Eine Länge lässt sich ohne Referenz oder in der Fahrt übernehmen',
        "return isAllowed(status, 'tool.length_from_position') ? null : de.tools.notNow;",
        'return null;',
      ],
      [
        'Was in der Spindel steckt, lässt sich mitten im Programm sagen',
        "canTell={isAllowed(status, 'tool.set_in_spindle')}",
        'canTell',
      ],
      [
        'Anlegen löscht eine Werkzeugtabelle, die nicht geladen ist',
        "table !== null && isAllowed(status, 'tool.table.update')",
        "isAllowed(status, 'tool.table.update')",
      ],
      [
        'Löscht ein Werkzeug ohne Rückfrage',
        "onPress={() => change('delete')}",
        "onPress={() => void remove({ entry: selected, id: 0, kind: 'delete', table })}",
      ],
      [
        'Beim Ändern bleibt der alte Eintrag stehen',
        'tools.filter(({ tool }) => tool !== entry?.tool) ?? []',
        'tools.filter(({ tool }) => tool !== undefined) ?? []',
      ],
      [
        'Beim Bearbeiten zählt das Werkzeug selbst als doppelt',
        'taken={othersThan(open.entry, open)}',
        'taken={open.table?.tools ?? []}',
      ],
      [
        'Wer ein Werkzeug anlegt, schickt die alte Länge des vermessenen mit',
        "const change = (kind: Kind) => show(deviating.length === 0 ? kind : 'deviations');",
        'const change = (kind: Kind) => show(kind);',
      ],
      [
        'Eine späte Antwort schließt den Dialog, der jetzt offen ist',
        'setOpen((now) => (now?.id === id ? null : now));',
        'setOpen(null);',
      ],
      [
        'Fällt die Steuerung aus, kommt „Was steckt?“ danach von selbst wieder',
        '    setOpen(null);\n  }\n',
        '  }\n',
      ],
      [
        'Löscht ein anderes Fenster das Werkzeug, verschwindet der offene Editor',
        "open?.kind === 'create' || open?.kind === 'edit' ? (",
        "open?.kind === 'create' || (open?.kind === 'edit' && tools.some(({ tool }) => tool === open.entry?.tool)) ? (",
      ],
      ['Ein neuer Dialog zeigt, was vorher nicht ging', '    setProblem(null);\n', ''],
    ],
  },
  {
    file: 'features/tools/tool-editor.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Eine Länge lässt sich ohne Bezugshöhe holen',
        'disabled={touchOffProblem !== null || !isSettled}',
        'disabled={!isSettled}',
      ],
      [
        'Die Länge vom Service landet im falschen Feld',
        '{ ...current, length_mm: String(data.length_mm) }',
        '{ ...current, diameter_mm: String(data.length_mm) }',
      ],
      [
        'Eine späte Antwort überschreibt die Länge, die jemand inzwischen tippt',
        'current.length_mm === before ?',
        "current.length_mm !== '' || before === '' ?",
      ],
      [
        'Warum es keine Länge gibt, sagt niemand',
        '{locked(measured.problem)}',
        '{de.tools.touchOffHint}',
      ],
      ['Ein Werkzeug ohne Durchmesser geht hinaus', '    diameter_mm > 0 &&\n', ''],
      [
        'Warum das Speichern nicht ging, steht nicht da',
        'const refusal = invalid ?? problem;',
        'const refusal = invalid;',
      ],
      [
        'Dieselbe Absage noch einmal bleibt außerhalb des Bildes',
        'key={`${attempts} ${refusal}`}',
        'key={refusal}',
      ],
      [
        'Ein zweiter Druck speichert noch einmal, und dann heißt es, die Tabelle sei veraltet',
        'disabled={isSaving} tone="primary" type="submit"',
        'tone="primary" type="submit"',
      ],
      [
        'Fuhr Z inzwischen weg, sagt der Dialog mit der Länge nichts',
        'here.hasMoved && here.at !== measuredAt',
        'here.hasMoved && here.at === measuredAt',
      ],
      [
        'Dass Z verfahren ist, steht noch da, wenn die Länge längst gerechnet ist',
        'here.hasMoved && here.at !== measuredAt',
        'here.hasMoved',
      ],
      [
        'Fährt Z nach dem Messen noch einmal weg, sagt der Dialog nichts mehr',
        'here.at !== measuredAt',
        'measuredAt === undefined',
      ],
      [
        'Fuhr Z inzwischen weg, nimmt ein Druck, der noch der alten Höhe galt, die Länge von dort',
        'disabled={touchOffProblem !== null || !isSettled}',
        'disabled={touchOffProblem !== null}',
      ],
      [
        'Eine Nummer gibt es zweimal',
        'taken.some((other) => other.tool === tool)',
        'taken.length < 0',
      ],
      [
        'Eine Tasche gibt es zweimal',
        '  return owner === undefined\n',
        '  return owner === undefined || owner.pocket === pocket\n',
      ],
    ],
  },
  {
    file: 'features/tools/deviations-dialog.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Warum sich die Maße nicht übernehmen ließen, steht unter den Knöpfen',
        '<DialogNote tone="danger">{problem}</DialogNote>',
        '<p className="note">{problem}</p>',
      ],
      [
        '„Maße von LinuxCNC“ speichert die alte Länge',
        'length_mm: measures.length_mm, diameter_mm',
        'length_mm: entry.length_mm, diameter_mm',
      ],
      [
        '„Maße der Tabelle“ übernimmt die von LinuxCNC',
        'onClick={() => onSave(tools)}',
        'onClick={() => onSave(withMeasures(tools, deviations))}',
      ],
      [
        'Dass ein Versatz zur Seite wegfällt, sagt niemand',
        '{hasSide ? (',
        '{hasSide && deviations.length > 9 ? (',
      ],
      [
        'Dass Z nach „Maße der Tabelle“ neu zu setzen ist, sagt niemand',
        '<p>{de.tools.deviationsZero}</p>',
        '',
      ],
      [
        'Zweimal „Maße der Tabelle“, und dann heißt es, die Tabelle sei veraltet',
        'useSettled(table.checksum) && !isSaving',
        'useSettled(table.checksum) && isSaving !== undefined',
      ],
    ],
  },
  {
    file: 'features/tools/in-spindle-dialog.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Warum „So ist es“ nicht galt, steht unter den Knöpfen',
        '<DialogNote tone="danger">{problem}</DialogNote>',
        '<p className="note">{problem}</p>',
      ],
      [
        'Vorgewählt ist, was die Steuerung ohnehin glaubt',
        'useState<number>();',
        'useState<number | undefined>(tool.number);',
      ],
      [
        'Verschwindet das angetippte Werkzeug von der Wahl, meldet „So ist es“ es trotzdem',
        'const [options] = useState(() => candidates(tool, selected));',
        'const options = candidates(tool, selected);',
      ],
      [
        'Ausgeschaltet ist „So ist es“ grau, und niemand sagt, warum',
        'canTell || isUnderway ? de.tools.otherTool : de.tools.notNow',
        'de.tools.otherTool',
      ],
      [
        'Gesagt wird das ausgewählte Werkzeug statt des angetippten',
        '{ tool: chosen }',
        '{ tool: selected ?? chosen }',
      ],
      [
        'Dass der Wechsel abgebrochen ist, steht nicht da',
        'if (doubtful_numbers.length > 0) {',
        'if (doubtful_numbers.length > 9) {',
      ],
      [
        'Nach einem Neustart heißt es, die Spindel sei leer',
        '  if (confirmed) return interpolate(believed, { tool: number });\n',
        '  if (confirmed || number === 0) return interpolate(believed, { tool: number });\n',
      ],
      [
        'Was zuletzt steckte, steht nicht zur Wahl',
        '[selected, tool.number, tool.last_number, ...tool.doubtful_numbers]',
        '[selected, tool.number, ...tool.doubtful_numbers]',
      ],
      [
        'Abgelehnt, und der Dialog ist trotzdem weg',
        "      if (response.status === 'accepted') return onClose();\n",
        '      if (response.status !== null) return onClose();\n',
      ],
    ],
  },
  {
    file: 'features/tools/length-reference-dialog.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Die Bezugshöhe entsteht, ohne dass jemand weiß, was steckt',
        'const isKnown = tool.confirmed && tool.doubtful_numbers.length === 0;',
        'const isKnown = true;',
      ],
      [
        'Nach einem abgebrochenen Wechsel entsteht die Bezugshöhe mit dem falschen Werkzeug',
        'const isKnown = tool.confirmed && tool.doubtful_numbers.length === 0;',
        'const isKnown = tool.confirmed;',
      ],
      [
        'Die Bezugshöhe gilt immer als mit leerer Spindel gesetzt',
        '{ tool: number });\n      if',
        '{ tool: 0 });\n      if',
      ],
      [
        'Welches Werkzeug den Punkt berühren muss, steht nicht da',
        'const touches = number === 0 ? de.tools.touchesEmpty : de.tools.touches;',
        'const touches = de.tools.touchesEmpty;',
      ],
      [
        'Warum sich die Höhe nicht merken ließ, steht unter den Knöpfen',
        '<DialogNote tone="danger">{problem}</DialogNote>',
        '<p className="note" role="alert">{problem}</p>',
      ],
      [
        'Fährt Z noch einmal weg, bleibt der Hinweis zur Bezugshöhe unter den Knöpfen',
        '<DialogNote key={here.at} tone="caution">',
        '<DialogNote tone="caution">',
      ],
      [
        'Fuhr Z inzwischen weg, sagt der Dialog zur Bezugshöhe nichts',
        '{here.hasMoved ? (',
        '{here.hasMoved && problem !== null ? (',
      ],
      [
        'Fuhr Z inzwischen weg, trifft ein Druck, der noch der alten Höhe galt',
        'content={`${text} ${here.at}`}',
        'content={text}',
      ],
    ],
  },
  {
    file: 'components/dialog-note.tsx',
    tests: ['origins-dialog', 'setup-view', 'tools-view'],
    faults: [
      [
        'Was in einem Dialog dazukommt, steht außerhalb des Bildes',
        '      ref={bringIntoView}\n',
        '',
      ],
      [
        'Ein Vorlesegerät meldet eine Absage erst, wenn gerade nichts anderes ist',
        "role={tone === 'danger' ? 'alert' : 'status'}",
        'role="status"',
      ],
    ],
  },
  {
    file: 'components/number-field.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Wer neben die 0 tippt und „-3“ schreibt, nullt auf -30',
        'if (!wasActive.current) event.currentTarget.select();',
        '',
      ],
      [
        'Ein zweites Tippen in die Zahl markiert wieder alles',
        '          wasActive.current = true;\n',
        '',
      ],
    ],
  },
  {
    file: 'state/use-standing-still.ts',
    tests: ['setup-view', 'tools-view'],
    faults: [
      [
        'Fährt ein anderes Fenster die Achse weg, sagt der Dialog nichts',
        'setHere({ at, hasMoved: true });',
        'setHere({ at, hasMoved: false });',
      ],
      [
        'Zittert der Istwert, lässt sich nichts nullen',
        'const movedMm = 0.02;',
        'const movedMm = 0;',
      ],
    ],
  },
  {
    file: 'features/setup/use-system-choice.ts',
    tests: ['setup-view', 'probing-dialog'],
    faults: [
      [
        'Bei mehreren Nullpunktsystemen ist das erste vorgewählt',
        'const [chosen, choose] = useState<Wcs>();',
        'const [chosen, choose] = useState<Wcs | undefined>(inUse[0]?.wcs);',
      ],
      [
        'Bei mehreren Nullpunktsystemen fragt niemand',
        'const only = systems.length === 1 ? systems[0] : chosen;',
        'const only = systems[0] ?? chosen;',
      ],
      [
        'Stellt ein anderes Fenster etwas um, springt die Wahl beim Nullen mit',
        'const systems = wcsValues.filter((wcs) => offered.includes(wcs));',
        'const systems = inUse.map(({ wcs }) => wcs);',
      ],
      [
        'Sind die Nullpunkte nicht zu lesen, wird trotzdem genullt',
        'wcs: origins === undefined ? undefined : only,',
        'wcs: only,',
      ],
    ],
  },
  {
    file: 'features/setup/system-choice.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Welches Programm zuletzt darin gefräst hat, steht nicht da',
        "typeof name === 'string' ? <small>{name}</small> : null",
        "typeof name === 'string' ? null : null",
      ],
    ],
  },
  {
    file: 'features/setup/zero-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Fährt die Achse noch einmal weg, bleibt der Hinweis beim Nullen unter den Knöpfen',
        '<DialogNote key={here.at} tone="caution">',
        '<DialogNote tone="caution">',
      ],
      [
        'Schaltet ein anderes Fenster aus, ist die Taste zum Nullen grau ohne Grund',
        '!canZero\n          ? de.setup.zeroNotNow',
        'wcs === undefined && !canZero\n          ? de.setup.zeroNotNow',
      ],
      [
        'Nach einer Fahrt trifft ein Druck, der noch der alten Stelle galt',
        'content={`${wcs} ${text} ${here.at}`}',
        'content={`${wcs} ${text}`}',
      ],
      [
        'Der Nullpunkt entsteht bei 0, gleich was jemand eingibt',
        'onConfirm({ axis, wcs, position_mm });',
        'onConfirm({ axis, wcs, position_mm: 0 });',
      ],
      [
        'Was keine Zahl ist, geht hinaus',
        'canConfirm={canZero && wcs !== undefined && isNumber}',
        'canConfirm={canZero && wcs !== undefined}',
      ],
      [
        'Der Nullpunkt lässt sich setzen, obwohl es nicht mehr geht',
        'canConfirm={canZero && wcs !== undefined && isNumber}',
        'canConfirm={wcs !== undefined && isNumber}',
      ],
    ],
  },
  {
    file: 'features/setup/origins-dialog.tsx',
    tests: ['origins-dialog'],
    faults: [
      [
        'Warum sich eine alte Änderung nicht zurücknehmen ließ, steht weit darüber',
        '<DialogNote tone="danger">{problem}</DialogNote>',
        '<p className="note" role="alert">{problem}</p>',
      ],
      [
        'Zurücknehmen geht ohne Rückfrage',
        'onClick={() => setDoubted(change)}',
        'onClick={() => void takeBack(change)}',
      ],
      [
        'Die Rückfrage nennt, was jetzt gilt, statt was dann gilt',
        'const { before } = change;',
        'const { after: before } = change;',
      ],
      [
        'Die Rückfrage nennt auch Achsen, die gar nicht zurückgehen',
        '  const parts = movedAxes(change).map(\n',
        '  const parts = axes.map(\n',
      ],
      [
        'Dass auch eine Drehung zurückgeht, sagt die Rückfrage nicht',
        '    parts.push(interpolate(de.origins.angle, { angle }));\n',
        '',
      ],
      [
        'Zurücknehmen steht auch, wo es nicht geht',
        '{change.can_be_taken_back ? (',
        '{change.id > 0 ? (',
      ],
      [
        'Warum es nicht zurückging, sagt niemand',
        "      if (response.status === 'rejected') setRefusal(rejectionText(response));\n",
        '',
      ],
      [
        'Dass sich gerade nichts festhalten lässt, sagt niemand',
        'refusal ?? error ?? history?.problem ?? null',
        'refusal ?? error ?? null',
      ],
      [
        'Was sich geändert hat, steht verkehrt herum da',
        'before: formatMillimetres(before[axis]),\n      after: formatMillimetres(after[axis]),',
        'before: formatMillimetres(after[axis]),\n      after: formatMillimetres(before[axis]),',
      ],
      [
        'Dass ein Nullpunkt gedreht ist, sagt niemand',
        "  if (rotation_deg === 0) return '';\n",
        "  if (rotation_deg !== null) return '';\n",
      ],
      [
        'Nach dem Schließen der Rückfrage lässt sich trotz Sperre zurücknehmen',
        '          canConfirm={canTakeBack}\n',
        '',
      ],
    ],
  },
  {
    file: 'state/use-zero-history.ts',
    tests: ['origins-dialog'],
    faults: [
      ['Ein neuer Verlauf wird nicht geholt', '[refresh, checksum]', '[refresh]'],
      [
        'Ein unlesbarer Verlauf sieht aus wie ein leerer',
        '      if (!isZeroHistory(response.data)) return setError(de.localErrors.invalidServiceResponse);\n',
        '      if (!isZeroHistory(response.data)) return setHistory({ changes: [], problem: null });\n',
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
      [
        'Was an einem Werkzeug nicht stimmt, sagt niemand',
        "response.status === 'rejected' ? rejectionText(response) : de.tools.updateError",
        "response.status === 'rejected' ? '' : de.tools.updateError",
      ],
      [
        'Warum sich die Werkzeugtabelle nicht lesen lässt, sagt niemand',
        "response.status === 'rejected' ? rejectionText(response) : de.tools.loadError",
        'de.tools.loadError',
      ],
    ],
  },
  {
    file: 'views/diagnostics-view.tsx',
    tests: ['diagnostics-view', 'connection'],
    faults: [
      [
        'Dass andere zusehen können, sieht nach nichts aus',
        "  open: 'notable',\n",
        "  open: 'normal',\n",
      ],
      [
        'Die Adresse zum Zusehen fehlt',
        "state === 'open' ? address : de.diagnostics.networkState[state]",
        "state === 'open' ? '' : de.diagnostics.networkState[state]",
      ],
      [
        'Warum niemand zusehen kann, steht nirgends',
        '{cause === null ? null : (',
        "{cause === null || state !== 'open' ? null : (",
      ],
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
        "const active = name === 'home' ? 'notable' : 'fault';",
        "const active = 'normal';",
      ],
      [
        'Ein fehlender Schalter sieht aus wie ein freier',
        'isActive === null ? de.diagnostics.noSwitch : isActive',
        'isActive',
      ],
      ['Ein fehlendes Signal ist grau wie ein ruhiges', "return 'unknown';", "return 'normal';"],
      [
        'Ein Antrieb ohne Störungsmeldung heißt „in Ordnung“',
        'if (isFaulty === null) return de.diagnostics.notConnected;',
        '',
      ],
      [
        'Eine Störung des Antriebs heißt „in Ordnung“',
        'return isFaulty ? de.diagnostics.faulty : de.diagnostics.fine;',
        'return de.diagnostics.fine;',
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
      [
        'Hinweis „nicht lesbar“ fehlt in der Diagnose',
        '      <UnreadableNotice status={status} />\n',
        '',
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
  {
    file: 'features/program/use-mdi.ts',
    tests: ['mdi-history', 'program-view'],
    faults: [
      [
        'Eine ausgeführte MDI-Zeile bleibt stehen',
        "    setValue((current) => (isDone(current) ? '' : current));\n",
        '',
      ],
      [
        'Was schon weitergetippt war, geht mit der alten MDI-Zeile verloren',
        "    setValue((current) => (isDone(current) ? '' : current));\n",
        "    setValue('');\n",
      ],
      [
        'Eine abgelehnte MDI-Zeile verschwindet',
        "        if (response.status !== 'accepted') return;\n",
        '',
      ],
      [
        'Eine zweite MDI-Zeile geht hinaus, während die erste unterwegs ist',
        'canExecute: !isUnderway && line.length > 0',
        'canExecute: line.length > 0',
      ],
      [
        'Nach der ersten MDI-Zeile geht keine mehr',
        '      .finally(() => setUnderway(false));',
        '      .finally(() => undefined);',
      ],
      [
        'Nach einem Abriss sagt niemand, dass die Zeile vielleicht schon lief',
        '.catch(() => setUnclear(line))',
        '.catch(() => undefined)',
      ],
      [
        'Der Hinweis dazu steht auch an jeder anderen Zeile',
        'isUnclear: unclear === line',
        'isUnclear: unclear !== null',
      ],
      [
        'Eine abgelehnte Zeile lässt vergessen, dass sie vielleicht schon lief',
        "        if (response.status !== 'accepted') return;\n        setUnclear(null);\n",
        "        setUnclear(null);\n        if (response.status !== 'accepted') return;\n",
      ],
      [
        'Der Hinweis zur Zeile ohne Antwort bleibt stehen, auch wenn sie danach lief',
        '        setUnclear(null);\n',
        '',
      ],
    ],
  },
  {
    file: 'api/profile-api.ts',
    tests: ['profile-api'],
    faults: [
      [
        'Profil: „womit es aktiviert ist, weiß niemand“ gilt als Fehler',
        '        if (response.status === 404) return null;\n',
        '',
      ],
      [
        'Profil: „gerade beschäftigt“ heißt beim Aktivieren „ungültige Antwort“',
        'if (!isActivation(document)) throw errorFrom(document, response.status);',
        'if (!isActivation(document)) throw invalidResponse(response.status);',
      ],
    ],
  },
  {
    file: 'api/answered.ts',
    tests: ['profile-api', 'program-api'],
    faults: [
      [
        'Ohne Antwort bleibt jede Taste für immer grau',
        'Promise.race([ask(patience.signal), neverCame])',
        'ask(patience.signal)',
      ],
      [
        'Nach dem Aufgeben belegt die Anfrage weiter eine Leitung',
        '      stop();\n    }, answersWithinMs);',
        '    }, answersWithinMs);',
      ],
      [
        'Was längst nicht mehr gewählt ist, wird trotzdem geholt',
        "  given?.addEventListener('abort', stop);\n",
        '',
      ],
      [
        'Was schon vorher nicht mehr gewählt ist, wird trotzdem geholt',
        '  if (given?.aborted === true) stop();\n',
        '',
      ],
    ],
  },
  {
    file: 'viz/axis-cross.ts',
    tests: ['preview-scene'],
    faults: [
      [
        'Vorschau: „X“ steht an der Y-Achse',
        'label.position.copy(directions[index]!)',
        'label.position.copy(directions[(index + 1) % directions.length]!)',
      ],
      [
        'Vorschau: Das Achsenkreuz dreht sich nicht mit',
        '    this.camera.quaternion.copy(view.quaternion);\n',
        '',
      ],
      [
        'Vorschau: Das nächste Bild ist so klein wie das Achsenkreuz',
        '    renderer.setViewport(0, 0, width, height);\n',
        '',
      ],
      ['Vorschau: Das Achsenkreuz löscht die Bahn', '    renderer.autoClear = false;\n', ''],
    ],
  },
  {
    file: 'viz/preview-scene.ts',
    tests: ['preview-scene'],
    faults: [
      [
        'Vorschau: Gefahrenes sieht aus wie Offenes und umgekehrt',
        "feed: { completed: 'done', active: 'active', remaining: 'feed' },",
        "feed: { completed: 'feed', active: 'active', remaining: 'done' },",
      ],
      [
        'Vorschau steht auf dem Kopf',
        'this.camera.up.set(0, 0, 1);',
        'this.camera.up.set(0, 0, -1);',
      ],
      [
        'Vorschau zeigt die Maschine von hinten',
        'const viewFrom = new Vector3(0.75, -1, 0.8);',
        'const viewFrom = new Vector3(0.75, 1, 0.8);',
      ],
    ],
  },
  {
    file: 'styles/views.css',
    tests: ['safety-styles'],
    faults: [
      [
        'Tastenkreuz: „Z+“ liegt unten, „Z−“ oben',
        ".jog-key[data-place='z-plus'] {\n  grid-area: 1 / 5;\n}\n\n.jog-key[data-place='z-minus'] {\n  grid-area: 3 / 5;\n}",
        ".jog-key[data-place='z-plus'] {\n  grid-area: 3 / 5;\n}\n\n.jog-key[data-place='z-minus'] {\n  grid-area: 1 / 5;\n}",
      ],
    ],
  },
];
