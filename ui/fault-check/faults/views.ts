import type { FaultyFile } from '../faults.ts';

/** Die Ansichten. */
export const viewFaults: readonly FaultyFile[] = [
  {
    file: 'views/setup-view.tsx',
    tests: ['setup-view', 'unavailable-functions'],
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
        "onPress={() => home('all', [], [])}",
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
        'Vom Endschalter weg: die Taste ist immer da',
        'axesOnLimit(status?.io).length === 0 ? null',
        'axesOnLimit(status?.io).length === 9 ? null',
      ],
      [
        'Vom Endschalter weg: die Taste geht auch mitten in einer Fahrt',
        'disabled={!availability.leaveLimit}',
        'disabled={false}',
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
      [
        'Fortsetzen ist nie gesperrt',
        'disabled={!availability.resume || isResuming}',
        'disabled={isResuming}',
      ],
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
        'original: saved, text: latest.text',
        'original: latest.original, text: latest.text',
      ],
      [
        'Ein spätes Hochladen tauscht das gewählte Programm aus',
        'if (isSame || current.name === descriptor.name) select(descriptor.name);',
        'select(descriptor.name);',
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
        'if (present.current.draft?.name === draft.name) setOverwriting(target);',
        'setOverwriting(target);',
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
        'Länge messen öffnet, obwohl es gesperrt ist',
        "  if (isFunctionUnavailable(status, 'probe')) return de.tools.measureLengthUnavailable;\n",
        '',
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
    file: 'features/setup/zero-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Fährt die Achse noch einmal weg, bleibt der Hinweis beim Nullen unter den Knöpfen',
        '<DialogNote key={here.at} tone="caution">',
        '<DialogNote tone="caution">',
      ],
      [
        'Bei mehreren Nullpunktsystemen ist das erste vorgewählt',
        'useState<Wcs>();',
        'useState<Wcs | undefined>(inUse[0]?.wcs);',
      ],
      [
        'Bei mehreren Nullpunktsystemen fragt niemand',
        'const only = systems.length === 1 ? systems[0] : chosen;',
        'const only = systems[0] ?? chosen;',
      ],
      [
        'Welches Programm zuletzt darin gefräst hat, steht nicht da',
        "typeof name === 'string' ? <small>{name}</small> : null",
        "typeof name === 'string' ? null : null",
      ],
      [
        'Stellt ein anderes Fenster etwas um, springt die Wahl beim Nullen mit',
        'const systems = wcsValues.filter((wcs) => offered.includes(wcs));',
        'const systems = inUse.map(({ wcs }) => wcs);',
      ],
      [
        'Sind die Nullpunkte nicht zu lesen, wird trotzdem genullt',
        'const wcs = origins === undefined ? undefined : only;',
        'const wcs = only;',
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
      [
        'Profil: der geprüfte Text geht nicht an den Service',
        'JSON.stringify({ v: 1, content, confirmed })',
        "JSON.stringify({ v: 1, content: '', confirmed })",
      ],
      [
        'Profil: ohne Antwort bleibt jede Taste für immer grau',
        'Promise.race([ask(patience.signal), tooLate])',
        'ask(patience.signal)',
      ],
      [
        'Profil: nach dem Aufgeben belegt die Anfrage weiter eine Leitung',
        '      patience.abort();\n',
        '',
      ],
    ],
  },
  {
    file: 'state/profile-text.ts',
    tests: ['profile-text', 'configuration-view'],
    faults: [
      [
        'Assistent: liest nur Angaben in doppelten Anführungszeichen',
        '? (plain ?? null) :',
        '? null :',
      ],
      [
        'Assistent: übersieht einen Abschnitt mit Leerzeichen in der Klammer',
        '`^\\\\s*\\\\[\\\\s*${section}\\\\s*\\\\]`',
        '`^\\\\[${section}\\\\]$`',
      ],
      [
        'Assistent: schreibt eine Angabe ein zweites Mal dazu',
        'lines.splice(at, isThere ? 1 : 0, line);',
        'lines.splice(at, 0, line);',
      ],
      [
        'Assistent: hält ein ungewohnt geschriebenes Profil für lesbar',
        '  if (!isWrittenAsUsual(text)) return null;\n',
        '',
      ],
      [
        'Assistent: liest in einem mehrzeiligen Text einen Abschnitt',
        `  if (/"""|'''/.test(text)) return false;\n`,
        '',
      ],
      [
        'Assistent: übersieht einen Abschnitt in Anführungszeichen',
        `      if (/["']/.test(title)) return false;\n`,
        '',
      ],
      [
        'Assistent: übersieht eine Angabe in Anführungszeichen',
        '      if (!/^[\\w-]+$/.test(key)) return false;\n',
        '',
      ],
      [
        'Assistent: ohne eine Angabe heißt es „Simulator“',
        'controllerTypes.find((known) => known === type) ?? null',
        "controllerTypes.find((known) => known === type) ?? 'sim'",
      ],
      [
        'Assistent: rät die erste Karte der Liste',
        'mesaBoards.find((known) => known === board) ?? null',
        'mesaBoards.find((known) => known === board) ?? mesaBoards[0]',
      ],
      [
        'Assistent: „Simulator“ lässt Karte und Adresse stehen',
        "controller === 'mesa' ? [] : ['board', 'ip']",
        "controller === 'mesa' ? [] : ['ip']",
      ],
      [
        'Assistent: löscht den Kommentar in der Zeile, die er ändert',
        ' + behind.replace(',
        " + ''.replace(",
      ],
      [
        'Assistent: ein erledigtes „TODO“ sperrt das Profil weiter',
        "behind.replace(/\\s*#.*TODO.*/, '')",
        'behind',
      ],
      [
        'Assistent: hält einen Namen, den er nicht lesen kann, für leer',
        '    // TOML kennt ein paar Zeichenfolgen mehr als JSON.\n    return null;\n',
        "    return { machineName: '', controller: null, mesaBoard: null, mesaIp: '' };\n",
      ],
    ],
  },
  {
    file: 'views/configuration-view.tsx',
    tests: ['configuration-view'],
    faults: [
      [
        'Ein Entwurf ist weg, ohne dass jemand gefragt hat',
        'onClick={() => setDoomed(profile.name)}',
        'onClick={() => void ask(() => remove(profile.name))}',
      ],
      [
        'Löschen lässt sich auch, was gilt oder galt',
        '              {profile.draft ? (\n                <TouchButton',
        "              {profile.name !== '' ? (\n                <TouchButton",
      ],
      [
        'Dass jemand das aktive Profil von Hand geändert hat, steht nirgends',
        '{profile.changed_by_hand ? <mark>',
        '{profile.changed_by_hand && profile.draft ? <mark>',
      ],
      [
        'Funktionstests gelten einer Fassung, mit der die Maschine nicht läuft',
        'from.active && isRunning && !from.changed_by_hand',
        'from.active && isRunning',
      ],
      [
        'Neben der Taste steht, es gelte genau das hier, obwohl die Maschine mit anderem läuft',
        'isChanged: isRegistered && registered?.changed_by_hand === true,',
        'isChanged: false,',
      ],
      [
        'Wessen Nullpunkte danach gelten, steht nirgends',
        '{validation.machine === null ? null : (',
        '{validation.machine === null || validation.valid ? null : (',
      ],
      [
        'Eine unlesbare Werkzeugtabelle sieht aus wie eine leere',
        '      ? de.configuration.machineToolsUnknown\n',
        '      ? interpolate(de.configuration.machineTools, { count: 0 })\n',
      ],
      [
        'Eine neue Maschine heißt eingerichtet',
        '  if (isNew) return interpolate(de.configuration.machineIsNew, { name });\n',
        '',
      ],
      [
        'Richtungstest fährt ohne das Häkchen zum Not-Aus',
        '<TouchButton disabled={!checks.estop} onClick={props.onDirectionTest} tone="danger">',
        '<TouchButton onClick={props.onDirectionTest} tone="danger">',
      ],
      [
        'Profil: Speichern schreibt den Assistenten in den Text',
        'await api.save(name, toml)',
        "await api.save(name, writeField(toml, 'controller', 'sim'))",
      ],
      [
        'Profil: ein altes Prüfergebnis steht neben einem neuen Text',
        'edit((current) => ({ revision: current.revision + 1, text }));',
        'edit(() => ({ text }));',
      ],
      [
        'Profil: dieselbe Karte noch einmal gewählt, und alle Haken sind weg',
        '    if (text === toml) return; // Dasselbe noch einmal gewählt. Jeder Haken gilt weiter.\n',
        '',
      ],
      [
        'Profil: Antworten und Haken gelten auch für einen anderen Text',
        'return [held.subject === subject ? held.value : nothing, hold] as const;',
        'return [held.value, hold] as const;',
      ],
      [
        'Profil: ein altes Prüfergebnis steht unter einem neuen Namen',
        'edit((current) => ({ name, revision: current.revision + 1 }));',
        'edit(() => ({ name }));',
      ],
      [
        'Profil: „gültig“ gilt auch für das, was jemand während der Prüfung tippt',
        '    if (edits.current !== checked) {\n',
        '    if (false) {\n',
      ],
      [
        'Profil: „aktivieren“ verfällt, wenn jemand die Ansicht gleich verlässt',
        '    if (edits.current !== checked) {\n',
        '    if (edits.current !== checked || hasLeft.current) {\n',
      ],
      [
        'Profil: bestätigte Warnungen gelten beim nächsten Profil weiter',
        '        opened: current.opened + 1,\n',
        '        opened: 1,\n',
      ],
      [
        'Profil: „Not-Aus ist geprüft“ gilt weiter, wenn jemand den Text ändert',
        'const atTheMachine = `${seen.changes} ${revision}`;',
        'const atTheMachine = `${seen.changes}`;',
      ],
      [
        'Profil: „Not-Aus ist geprüft“ gilt weiter, wenn die Steuerung neu startet',
        'const atTheMachine = `${seen.changes} ${revision}`;',
        'const atTheMachine = `${revision}`;',
      ],
      [
        'Profil: Funktionstests gibt es auch zu einem Text, der nicht läuft',
        'isActive && toml === activatedToml && !registered.changed_by_hand;',
        'isActive && !registered.changed_by_hand;',
      ],
      [
        'Profil: wer die Ansicht wechselt, verliert alles Geschriebene',
        "isUntouched.current = opened === 0 && toml === '';",
        'isUntouched.current = true;',
      ],
      [
        'Profil: was jemand ohne ein einziges Profil anfängt, ist nach einem Wechsel weg',
        "isUntouched.current = opened === 0 && toml === '';",
        'isUntouched.current = opened === 0;',
      ],
      [
        'Profil: nach dem Verlassen der Ansicht kommt noch ein anderes in den Editor',
        '      hasLeft.current = true;\n',
        '',
      ],
      [
        'Profil: dass nichts aktiviert ist, steht nur über der Liste',
        '      onNotActivated(message, isOpen ? profile : undefined);\n',
        '',
      ],
      [
        'Profil: warum es sonst nicht weitergeht, steht nur über der Liste',
        '        onFailure(reason);\n',
        '',
      ],
      [
        'Profil: eine Absage gilt als offen, bis der Status etwas anderes zeigt',
        'onNotActivated(message, isOpen ? profile : undefined);',
        'onNotActivated(message, profile);',
      ],
      [
        'Profil: in der Ansicht nimmt ein anderes Fenster die Absage zurück',
        'setError(isOpen ? { message, open } : { message });',
        'setError({ message, open });',
      ],
      [
        'Profil: dass der Service den Auftrag angenommen hat, sagt die Ansicht niemandem',
        '      onAccepted();\n',
        '',
      ],
      ['Profil: dass jemand es noch einmal versucht, erfährt niemand', '    onAttempt();\n', ''],
      [
        'Profil: ohne Antwort heißt es, es sei nicht aktiviert',
        'isOpen ? maybeActivated : notActivated',
        'notActivated',
      ],
      [
        'Profil: auch nach einer Absage heißt es, es sei offen',
        'isUnanswered ? new OutcomeIsOpen(cause.message) : cause',
        'new OutcomeIsOpen(messageFrom(cause))',
      ],
      [
        'Profil: es gilt doch, und in der Ansicht steht noch das Gegenteil',
        '(isMadeUpFor(error?.open, activation) ? undefined : error?.message)',
        '(error?.message)',
      ],
      [
        'Profil: neben der Taste steht nicht, welches gilt',
        '<p className="hint">{props.inForce}</p>\n      <div className="actions">',
        '<div className="actions">',
      ],
      [
        'Profil: im Assistenten steht neben der Taste nicht, welches gilt',
        '<p className="hint">{props.inForce}</p>\n      <ActivateButton',
        '<ActivateButton',
      ],
      [
        'Profil: neben der Taste steht nicht, dass noch keines gilt',
        'if (name === undefined) return noneInForce;',
        "if (name === undefined) return '';",
      ],
      [
        'Profil: hat ein anderes Fenster unter diesem Namen andere Werte aktiviert, sieht man es nicht',
        'sameText: isHere && activatedToml !== null ? toml === activatedToml : undefined,',
        'sameText: isHere ? true : undefined,',
      ],
      [
        'Profil: zu einem ganz anderen heißt es, es stehe so im Editor',
        'sameText: isHere && activatedToml !== null ? toml === activatedToml : undefined,',
        'sameText: toml === activatedToml,',
      ],
      [
        'Profil: kam einmal keine Antwort, gilt es für immer mit anderen Werten als hier',
        'isHere && activatedToml !== null ? toml === activatedToml : undefined,',
        'isHere ? toml === activatedToml : undefined,',
      ],
      [
        'Profil: lässt sich das geltende nicht mehr lesen, vergleicht die Ansicht mit dem alten Text',
        '        setInUse(null);\n',
        '',
      ],
      [
        'Profil: ließ sich nur der Text des geltenden nicht lesen, gibt es keinen neuen Versuch',
        '(profiles === null || inUse === null) && !isLoading',
        'profiles === null && !isLoading',
      ],
      [
        'Profil: läuft eines, das die Ablage nicht kennt, vergleicht die Ansicht mit dem falschen',
        'const isHere = isRegistered && running === toProfileName(profileName);',
        'const isHere = running === toProfileName(profileName);',
      ],
      [
        'Profil: im Expertenmodus ist die Taste für das bisherige ohne Steuerung gesperrt',
        'isInForce={isRunning && testStepsAllowed}\n          onActivate',
        'isInForce={testStepsAllowed}\n          onActivate',
      ],
      [
        'Profil: in der Ablage geändert, lässt sich das geltende nicht noch einmal aktivieren',
        'isInForce={isRunning && testStepsAllowed}\n          onActivate',
        'isInForce={isRunning && isActive}\n          onActivate',
      ],
      [
        'Profil: ist die Ansicht schon offen, fehlt der Entwurf, den die Störung nennt',
        '    if (!hasSwitched && !hasNewReason && (',
        '    if (!hasSwitched && (',
      ],
      [
        'Profil: jede neue Verbindung mit demselben Grund lädt die Liste noch einmal',
        'failure: isRunning ? null : (failure ?? last.failure),',
        'failure,',
      ],
      [
        'Profil: lief die Steuerung dazwischen, gilt derselbe Grund als bekannt',
        'failure: isRunning ? null : (failure ?? last.failure),',
        'failure: failure ?? last.failure,',
      ],
      [
        'Profil: neben der Taste gilt es auch, wenn die Steuerung gar nicht läuft',
        '  const text = !isRunning\n    ? wasInForce\n    : isMissing',
        '  const text = isMissing',
      ],
      [
        'Profil: läuft ein Profil, das die Ablage nicht kennt, steht da noch das alte',
        "const running = activation?.state === 'ready' ? activation.name : registered?.name;",
        'const running = registered?.name;',
      ],
      [
        'Profil: läuft die Steuerung nicht, heißt das letzte das, was die Ablage nicht kennt',
        'describeInForce(isRunning ? running : registered?.name, {',
        'describeInForce(running, {',
      ],
      [
        'Profil: was schon gilt, lässt sich noch einmal aktivieren',
        'props.isBusy || props.isInForce || !isPossible',
        'props.isBusy || !isPossible',
      ],
      [
        'Profil: läuft die Steuerung nicht, lässt sich das bisherige nicht wieder aktivieren',
        'from.active && isRunning && !from.changed_by_hand\n',
        'from.active && !from.changed_by_hand\n',
      ],
      [
        'Profil: ohne Steuerung ist die Taste für das bisherige gesperrt',
        'isInForce={isRunning && testStepsAllowed}\n          onCheck={check}\n          onController',
        'isInForce={testStepsAllowed}\n          onCheck={check}\n          onController',
      ],
      [
        'Profil: eine neue Liste löscht den Grund, warum nichts aktiviert ist',
        '        setInUse({ text: activated });\n        setListError(null);\n',
        '        setInUse({ text: activated });\n        setListError(null);\n        setError(null);\n',
      ],
      [
        'Profil: der Auftrag nennt den Text nicht, den jemand geprüft hat',
        '.activate(toProfileName(profileName), toml, confirmed)',
        ".activate(toProfileName(profileName), '', confirmed)",
      ],
      [
        'Profil: nach dem Wiederkommen kommt keines mehr in den Editor',
        '    hasLeft.current = false;\n',
        '    hasLeft.current = true;\n',
      ],
      [
        'Profil: eine zweite Anfrage vergleicht mit einem alten Stand',
        '    setIsAsking(true);\n',
        '',
      ],
      [
        'Profil: nach einem Fehler nimmt die Seite nichts mehr an',
        '      setIsAsking(false);\n',
        '',
      ],
      [
        'Profil: ohne neue Liste gilt die alte weiter',
        '        setProfiles(descriptors);\n        setInUse(null);\n',
        '',
      ],
      [
        'Profil: lässt sich das aktive nicht lesen, fehlt die ganze Liste',
        '        setProfiles(descriptors);\n        setInUse(null);\n',
        '        setProfiles(null);\n        setInUse(null);\n',
      ],
      [
        'Profil: wer nach „aktivieren“ noch tippt und geht, erfährt nicht, dass nichts aktiviert ist',
        '      throw new Error(de.configuration.changedMeanwhile);\n',
        '      setNotice(de.configuration.changedMeanwhile);\n      return result;\n',
      ],
      [
        'Profil: die Meldungszeile nennt den Grund nicht',
        '        message: reason,\n        name: profile,\n',
        "        message: '',\n        name: profile,\n",
      ],
      [
        'Profil: nach einem Neustart der Steuerung nennt die Liste noch das alte',
        'if (!hasSwitched && !hasNewReason && (!isRunning || last.isRunning)) {',
        'if (!hasSwitched && !hasNewReason) {',
      ],
      [
        'Profil: Ungespeichertes geht ohne Frage verloren',
        'toml === stored.text ? void open(opening) : setWaiting(opening);',
        'void open(opening);',
      ],
      [
        'Profil: eine späte Antwort beim Speichern gilt für den nächsten Entwurf',
        '(current.opened === opened ? change(current) : {})',
        '(current.opened >= 0 ? change(current) : {})',
      ],
      [
        'Profil: ohne Liste lässt sich trotzdem schreiben',
        "{isLoading || profiles === null ? null : mode === 'wizard' ? (",
        "{isLoading ? null : mode === 'wizard' ? (",
      ],
      [
        'Profil: lässt sich aktivieren, während der Auftrag läuft',
        "isAsking || activatingSince === seen.changes || activation?.state === 'starting';",
        "isAsking || activation?.state === 'starting';",
      ],
      [
        'Profil: lässt sich noch einmal aktivieren, bis der Status den Wechsel zeigt',
        'isAccepted ? showsActivationAfterMs : 0',
        'isAccepted ? 0 : 0',
      ],
      [
        'Profil: lässt sich aktivieren, während die Steuerung neu startet',
        "isAsking || activatingSince === seen.changes || activation?.state === 'starting';",
        'isAsking || activatingSince === seen.changes;',
      ],
      [
        'Assistent: zweimal „Weiter“ überspringt einen Schritt',
        'current.opened === opened ? { step: step + 1 } : {}',
        'current.opened === opened ? { step: current.step + 1 } : {}',
      ],
      [
        'Profil: der erste Text der Liste verdrängt ein schon geprüftes Profil',
        'if (text !== null && edits.current === asked && !hasLeft.current) {',
        'if (text !== null && !hasLeft.current) {',
      ],
      [
        'Profil: wer die Ansicht gleich verlässt, bekommt trotzdem ein Profil in den Editor',
        'if (text !== null && edits.current === asked && !hasLeft.current) {',
        'if (text !== null && edits.current === asked) {',
      ],
      [
        'Profil: geöffnet wird, was zuletzt ankommt',
        'if (edits.current !== asked || hasLeft.current) {',
        'if (hasLeft.current) {',
      ],
      [
        'Profil: lässt sich ausfüllen, bevor es geladen ist',
        "{isLoading || profiles === null ? null : mode === 'wizard' ? (",
        "{mode === 'wizard' ? (",
      ],
      [
        'Profil: überschreibt, was ein anderes Gerät inzwischen angelegt hat',
        '    const known = descriptors.find((profile) => profile.name === name);',
        '    const known = profiles?.find((profile) => profile.name === name);',
      ],
      [
        'Profil: eine Liste, die zu spät kommt, ersetzt die neue',
        '      if (isLatest()) setProfiles(descriptors);\n',
        '      setProfiles(descriptors);\n',
      ],
      [
        'Profil: ein Text, der zu spät kommt, zählt als der geltende',
        '      if (isLatest()) {\n        setInUse({ text: activated });\n',
        '      {\n        setInUse({ text: activated });\n',
      ],
      [
        'Profil: ein Fehler, der zu spät kommt, löscht die neue Liste',
        '      if (isLatest()) {\n        setProfiles(descriptors);\n',
        '      {\n        setProfiles(descriptors);\n',
      ],
      [
        'Profil: scheitert die Liste beim Speichern, gibt es angeblich nur den eigenen Entwurf',
        'current && replaceDescriptor(current, descriptor)',
        'replaceDescriptor(current ?? [], descriptor)',
      ],
      [
        'Profil: nach dem Speichern steht wieder die Liste von davor da',
        '    if (question === questions.current) setProfiles(descriptors);\n',
        '    setProfiles(descriptors);\n',
      ],
      [
        'Profil: der Richtungstest geht auch, wenn niemand weiß, welcher Text gilt',
        'isActive && toml === activatedToml && !registered.changed_by_hand;',
        'isActive && [null, toml].includes(activatedToml) && !registered.changed_by_hand;',
      ],
      [
        'Profil: ein von Hand geändertes gleicht angeblich dem, womit die Maschine arbeitet',
        'const isAsFiled = isFiled && !active.changed_by_hand;',
        'const isAsFiled = isFiled;',
      ],
      [
        'Profil: gibt es die Datei nicht mehr, scheitert schon das Lesen der Liste',
        'const isFiled = active !== undefined && !active.file_missing;',
        'const isFiled = active !== undefined;',
      ],
      [
        'Profil: gibt es seine Datei nicht mehr, steht neben der Taste nichts davon',
        'isMissing: isRegistered && registered?.file_missing === true,',
        'isMissing: false,',
      ],
      [
        'Profil: dass seine Datei fehlt, steht nicht in der Liste',
        '{profile.file_missing ? <mark>',
        '{profile.file_missing && profile.draft ? <mark>',
      ],
      [
        'Profil: ein Entwurf aus einem Profil ohne Datei lässt sich nicht öffnen',
        'await (file_missing ? api.readActivated(name) : api.read(name))',
        'await api.read(name)',
      ],
      [
        'Profil: ohne seine Datei lässt sich ein Profil angeblich wieder verwenden',
        'if (from.file_missing) return [[de.configuration.newDraft, asDraft]];',
        '',
      ],
      [
        'Profil: weiß niemand, womit es aktiviert ist, heißt es „keine Abweichung“',
        'props.diff === null ? de.configuration.unknownDiff : de.configuration.noDiff',
        'de.configuration.noDiff',
      ],
      ['Profil: „1 Werkzeuge“', 'tools === 1\n', 'tools === -1\n'],
      [
        'Profil: überschreibt einen anderen Entwurf mit dem Namen',
        'if (known?.draft === true && !own.some((one) => one.name === name)) {',
        'if (false) {',
      ],
      [
        'Profil: auch was gespeichert ist, geht angeblich verloren',
        '    keep(() => ({ stored: now }));\n',
        '',
      ],
      [
        'Profil: die Taste sagt nicht, welches aktiv wird',
        'interpolate(de.configuration.apply, { name: toProfileName(props.profileName) })',
        "interpolate(de.configuration.apply, { name: '' })",
      ],
      [
        'Profil: „Fräse“ heißt gespeichert fr-se',
        "    .replace(/[äöüß]/g, (letter) => spelledOut[letter] ?? '')\n",
        '',
      ],
      [
        'Profil: ein gespeicherter Entwurf bekommt still einen anderen Namen',
        '  if (/^[a-z][a-z0-9-]{0,63}$/.test(value)) return value;\n',
        '',
      ],
      [
        'Assistent: zeigt zu einem Entwurf die Endschalter der laufenden Maschine',
        '{props.directionAllowed ? (\n        <>\n          <p>{de.configuration.liveLimits}</p>',
        '{props.status !== null ? (\n        <>\n          <p>{de.configuration.liveLimits}</p>',
      ],
      [
        'Assistent: geht ohne geprüfte Achsen weiter',
        'return mustCheck(checks.axes, true);',
        'return mustCheck(checks.axes);',
      ],
      [
        'Profil: Prüfen überschreibt ein früheres Profil',
        'if (known?.draft === false) {',
        'if (false) {',
      ],
      [
        'Profil: ein geändertes früheres Profil gilt als unverändert',
        'if (present === toml) return name;',
        'return name;',
      ],
      [
        'Profil: der alte Text kommt zurück, obwohl der Entwurf inzwischen berichtigt ist',
        'if (present !== null && present !== toml && !own.some(({ text }) => text === present)) {',
        'if (false) {',
      ],
      [
        'Profil: das eigene Speichern gilt als das eines anderen',
        'const own = [stored, ...sent];',
        'const own = [stored];',
      ],
      [
        'Profil: zurück zu einem früheren führt kein Knopf',
        '[de.configuration.reuse, { from, name, step: last }]',
        '[de.configuration.newDraft, { from, name, step: last }]',
      ],
      [
        'Profil: ein Entwurf heißt wie ein anderes Profil',
        '? nextDraftName(first.name, found.descriptors)',
        '? `draft-${first.name}`',
      ],
      ['Assistent: verlangt keine Karte', 'mesaBoard !== null && isIpv4(mesaIp)', 'isIpv4(mesaIp)'],
      [
        'Profil: eine bestätigte Warnung genügt für alle',
        'validation.warnings.every(({ id }) => confirmed.includes(id))',
        '(validation.warnings.length === 0 || confirmed.length > 0)',
      ],
      [
        'Profil: eine Bestätigung lässt sich nicht zurücknehmen',
        'warnings: isRead ? [...others, id] : others',
        'warnings: [...others, id]',
      ],
      [
        'Profil: eine neue Warnung wird ungelesen mitbestätigt',
        'if (!canActivate(result, checks.warnings)) {',
        'if (!result.valid) {',
      ],
      [
        'Profil: sagt dem Service nicht, was bestätigt ist',
        'result.warnings.map(({ id }) => id)',
        '[] as string[]',
      ],
      [
        'Profil: eine fremde Karte fällt nicht auf',
        "props.detection.controller.matches === false ? 'danger' : undefined",
        'undefined',
      ],
      [
        'Assistent: ein fehlender Schalter heißt „frei“',
        'isActive === null\n            ? de.diagnostics.notConnected\n            : isActive',
        'isActive',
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
