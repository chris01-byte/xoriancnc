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
        "onPress={() => home('all', [], [])}",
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
      [
        'Setzt einen Nullpunkt, von dem niemand weiß, welcher es ist',
        '          canConfirm={activeWcs !== undefined}\n',
        '',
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
        'Anlegen löscht eine Werkzeugtabelle, die nicht geladen ist',
        "table !== null && isAllowed(status, 'tool.table.update')",
        "isAllowed(status, 'tool.table.update')",
      ],
      [
        'Löscht ein Werkzeug ohne Rückfrage',
        "onPress={() => show('delete')}",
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
      [
        'Eine Länge lässt sich mit G43 übernehmen',
        'return status.tool.length_offset_active ? de.tools.touchOffCorrected : null;',
        'return null;',
      ],
      [
        'Eine Länge lässt sich ohne Referenz übernehmen',
        '  if (!axes.every((axis) => status.homed?.[axis])) return de.commandReasons.not_homed;\n',
        '',
      ],
      [
        'Eine Länge lässt sich ohne bekannte Korrektur übernehmen',
        'status.tool === undefined || status.homed === undefined) {\n    return de.tools.touchOffUnknown;\n  }\n  if (!axes.every((axis) => status.homed?.[axis])) return de.commandReasons.not_homed;\n  if (status.position.shifted) return de.tools.touchOffShifted;\n  return status.tool.length_offset_active ?',
        'status.homed === undefined) {\n    return de.tools.touchOffUnknown;\n  }\n  if (!axes.every((axis) => status.homed?.[axis])) return de.commandReasons.not_homed;\n  if (status.position.shifted) return de.tools.touchOffShifted;\n  return status.tool?.length_offset_active === true ?',
      ],
      [
        'Eine Länge lässt sich übernehmen, solange alles verschoben ist',
        '  if (status.position.shifted) return de.tools.touchOffShifted;\n',
        '',
      ],
      [
        'Beim Bearbeiten zählt das Werkzeug selbst als doppelt',
        "taken={tools.filter((tool) => open !== 'edit' || tool !== selected)}",
        'taken={tools}',
      ],
      [
        'Werkzeugtabelle: Länge und Durchmesser vertauscht',
        '<td>{formatMillimetres(entry.diameter_mm)}</td>\n                  <td>{formatMillimetres(entry.length_mm)}</td>',
        '<td>{formatMillimetres(entry.length_mm)}</td>\n                  <td>{formatMillimetres(entry.diameter_mm)}</td>',
      ],
      ['Ein neuer Dialog zeigt, was vorher nicht ging', '    setProblem(null);\n', ''],
      [
        'Niemand sagt, warum ein Werkzeug nicht gespeichert ist',
        '    if (why !== null) return setProblem(why);\n',
        '    if (why !== null) return;\n',
      ],
      [
        'Ein spätes Speichern schließt den Dialog zu einem anderen Werkzeug',
        '    if (own !== dialogs.current) return;\n',
        '',
      ],
      [
        'Ein spätes Löschen meldet seinen Fehler im falschen Dialog',
        '    if (own === dialogs.current) setProblem(why);\n',
        '    setProblem(why);\n',
      ],
    ],
  },
  {
    file: 'features/tools/tool-editor.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Eine Länge lässt sich ohne Position übernehmen',
        '            disabled={touchOffProblem !== null}\n',
        '',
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
      ['Warum das Speichern nicht ging, steht nicht da', '{invalid ?? problem}', '{invalid}'],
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
      [
        'Eine unlesbare Position lässt die Rückfrage zur Länge offen',
        'touchOff !== null && touchOffProblem === null',
        'touchOff !== null',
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
        'const testStepsAllowed = isActive && toml === activeToml;',
        'const testStepsAllowed = isActive;',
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
        'sameText: isHere && activeToml !== null ? toml === activeToml : undefined,',
        'sameText: isHere ? true : undefined,',
      ],
      [
        'Profil: zu einem ganz anderen heißt es, es stehe so im Editor',
        'sameText: isHere && activeToml !== null ? toml === activeToml : undefined,',
        'sameText: toml === activeToml,',
      ],
      [
        'Profil: kam einmal keine Antwort, gilt es für immer mit anderen Werten als hier',
        'isHere && activeToml !== null ? toml === activeToml : undefined,',
        'isHere ? toml === activeToml : undefined,',
      ],
      [
        'Profil: lässt sich das geltende nicht mehr lesen, vergleicht die Ansicht mit dem alten Text',
        '      setActiveToml(null);\n',
        '',
      ],
      [
        'Profil: ließ sich nur der Text des geltenden nicht lesen, gibt es keinen neuen Versuch',
        '(profiles === null || activeToml === null) && !isLoading',
        'profiles === null && !isLoading',
      ],
      [
        'Profil: läuft eines, das die Ablage nicht kennt, vergleicht die Ansicht mit dem falschen',
        'const isHere = running === registered && running === toProfileName(profileName);',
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
        '  const text = !isRunning\n    ? wasInForce\n    : sameText',
        '  const text = sameText',
      ],
      [
        'Profil: läuft ein Profil, das die Ablage nicht kennt, steht da noch das alte',
        "const running = activation?.state === 'ready' ? activation.name : registered;",
        'const running = registered;',
      ],
      [
        'Profil: läuft die Steuerung nicht, heißt das letzte das, was die Ablage nicht kennt',
        'describeInForce(isRunning ? running : registered, {',
        'describeInForce(running, {',
      ],
      [
        'Profil: was schon gilt, lässt sich noch einmal aktivieren',
        'props.isBusy || props.isInForce || !isPossible',
        'props.isBusy || !isPossible',
      ],
      [
        'Profil: läuft die Steuerung nicht, lässt sich das bisherige nicht wieder aktivieren',
        'from.active && isRunning\n',
        'from.active\n',
      ],
      [
        'Profil: ohne Steuerung ist die Taste für das bisherige gesperrt',
        'isInForce={isRunning && testStepsAllowed}\n          onCheck={check}\n          onController',
        'isInForce={testStepsAllowed}\n          onCheck={check}\n          onController',
      ],
      [
        'Profil: eine neue Liste löscht den Grund, warum nichts aktiviert ist',
        '        setActiveToml(activeText);\n        setListError(null);\n',
        '        setActiveToml(activeText);\n        setListError(null);\n        setError(null);\n',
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
        '        setProfiles(descriptors);\n        setActiveToml(null);\n',
        '',
      ],
      [
        'Profil: lässt sich das aktive nicht lesen, fehlt die ganze Liste',
        '        setProfiles(descriptors);\n        setActiveToml(null);\n',
        '        setProfiles(null);\n        setActiveToml(null);\n',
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
        'if (edits.current === asked && !hasLeft.current) {',
        'if (!hasLeft.current) {',
      ],
      [
        'Profil: wer die Ansicht gleich verlässt, bekommt trotzdem ein Profil in den Editor',
        'if (edits.current === asked && !hasLeft.current) {',
        'if (edits.current === asked) {',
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
        '      if (isLatest()) {\n        setActiveToml(activeText);\n',
        '      {\n        setActiveToml(activeText);\n',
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
        'const testStepsAllowed = isActive && toml === activeToml;',
        'const testStepsAllowed = isActive && [null, toml].includes(activeToml);',
      ],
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
