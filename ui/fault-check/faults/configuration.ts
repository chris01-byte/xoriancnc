import type { FaultyFile } from '../faults.ts';

/** Profile ausfüllen und aktivieren, Einrichtbetrieb, Parken und Inbetriebnahme. */
export const configurationFaults: readonly FaultyFile[] = [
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
        'Dass jemand das aktive Profil von Hand geändert hat, steht nirgends',
        '{profile.changed_by_hand ? <mark>',
        '{profile.changed_by_hand && profile.draft ? <mark>',
      ],
      [
        'Profil: von Hand geändert, lässt es sich nicht wieder aktivieren',
        'from.active && isRunning && !from.changed_by_hand',
        'from.active && isRunning',
      ],
      [
        'Neben der Taste steht, es gelte genau das hier, obwohl die Maschine mit anderem läuft',
        'isChanged: isRegistered && registered?.changed_by_hand === true,',
        'isChanged: false,',
      ],
      [
        'Profil: Prüfung und Antworten gelten auch für einen anderen Text',
        'return [held.subject === subject ? held.value : nothing, hold] as const;',
        'return [held.value, hold] as const;',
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
        'Profil: ein Text, mit dem die Maschine nicht läuft, gilt schon als aktiv',
        'isActive && toml === activatedToml && !registered.changed_by_hand;',
        'isActive && !registered.changed_by_hand;',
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
        'Profil: eine neue Liste löscht den Grund, warum nichts aktiviert ist',
        '        setInUse({ text: activated });\n        setListError(null);\n',
        '        setInUse({ text: activated });\n        setListError(null);\n        setError(null);\n',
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
        '        setInUse(null);\n',
      ],
      [
        'Profil: lässt sich das aktive nicht lesen, fehlt die ganze Liste',
        '        setProfiles(descriptors);\n        setInUse(null);\n',
        '        setProfiles(null);\n        setInUse(null);\n',
      ],
      [
        'Profil: wer nach „aktivieren“ noch tippt, erfährt nicht, warum nichts aktiviert ist',
        'throw new Error(de.configuration.changedMeanwhile);',
        "throw new Error('');",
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
        'Profil: geöffnet wird, was zuletzt ankommt',
        'if (edits.current !== asked || hasLeft.current) {',
        'if (hasLeft.current) {',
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
        'Profil: weiß niemand, welcher Text gilt, gilt der im Editor als aktiv',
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
        'Profil: Prüfen überschreibt ein früheres Profil',
        'if (known?.draft === false) {',
        'if (false) {',
      ],
      [
        'Profil: das eigene Speichern gilt als das eines anderen',
        'const own = [stored, ...sent];',
        'const own = [stored];',
      ],
      [
        'Profil: ein Entwurf heißt wie ein anderes Profil',
        "const asDraft: Opening = { from, name: nextDraftName(name, profiles), page: 'form' };",
        "const asDraft: Opening = { from, name: `draft-${name}`, page: 'form' };",
      ],
      [
        'Profil: sagt dem Service nicht, was bestätigt ist',
        'result.warnings.map(({ id }) => id)',
        '[] as string[]',
      ],
      [
        'Löschen lässt sich auch, was gilt oder galt',
        '                {profile.draft ? (\n                  <TouchButton',
        "                {profile.name !== '' ? (\n                  <TouchButton",
      ],
      [
        'Profil: läuft die Steuerung nicht, lässt sich das bisherige nicht wieder aktivieren',
        'if (from.active && isRunning && !from.changed_by_hand)',
        'if (from.active && !from.changed_by_hand)',
      ],
      [
        'Profil: ohne Steuerung ist die Taste für das bisherige gesperrt',
        'isInForce={isRunning && isWhatRuns}',
        'isInForce={isWhatRuns}',
      ],
      [
        'Profil: in der Ablage geändert, lässt sich das geltende nicht noch einmal aktivieren',
        'isInForce={isRunning && isWhatRuns}',
        'isInForce={isRunning && isActive}',
      ],
      [
        'Profil: der Auftrag nennt den Text nicht, den jemand geprüft hat',
        '          toml,\n          result.warnings.map',
        "          '',\n          result.warnings.map",
      ],
      [
        'Profil: „Angaben“ geht auf, bevor jemand etwas gewählt hat',
        'const hasEditor = !isLoading && profiles !== null && opened > 0;',
        'const hasEditor = !isLoading && profiles !== null;',
      ],
      [
        'Profil: ein geändertes früheres Profil gilt als unverändert',
        'if (present === text) return name;',
        'return name;',
      ],
      [
        'Profil: der alte Text kommt zurück, obwohl der Entwurf inzwischen berichtigt ist',
        'if (present !== null && present !== text && !own.some((one) => one.text === present)) {',
        'if (false) {',
      ],
      [
        'Profil: zurück zu einem früheren führt kein Knopf',
        "[de.configuration.reuse, { from, name, page: 'check' }]",
        "[de.configuration.newDraft, { from, name, page: 'check' }]",
      ],
      [
        'Profil: eine neue Warnung wird ungelesen mitbestätigt',
        'if (!canActivate(result, read, isSameMachine)) {',
        'if (!result.valid) {',
      ],
      [
        'Profil: der Service erfährt nicht, ob es dieselbe Maschine ist',
        'asksForIdentity ? (isSameMachine ?? false) : undefined',
        'asksForIdentity ? false : undefined',
      ],
      [
        'Profil: die Prüfseite prüft nicht von selbst',
        'if (!checksNow || tried.current === subject) return undefined;',
        "if (!checksNow || subject !== '') return undefined;",
      ],
      [
        'Profil: scheitert die Prüfung, fragt die Seite ohne Ende weiter',
        'if (!checksNow || tried.current === subject) return undefined;',
        'if (!checksNow) return undefined;',
      ],
      [
        'Profil: beim Wechsel der Seite fehlt, was eben noch getippt ist',
        '      await currentText();\n      setBlocker(null);',
        '      setBlocker(null);',
      ],
      [
        'Profil: dass eine Zahl unbrauchbar ist, steht nirgends',
        '      setBlocker(messageFrom(cause));\n',
        '      setBlocker(null);\n',
      ],
      [
        'Profil: ein neues, noch leeres gilt als ungespeichert',
        'isBlank ? { text, stored: { ...current.stored, text } } : { text }',
        'isBlank ? { text, stored: current.stored } : { text }',
      ],
      [
        'Profil: jedes geöffnete beginnt auf der Seite des vorigen',
        "        formPage: 'machine',\n        name,\n        opened",
        '        name,\n        opened',
      ],
      [
        'Inbetriebnahme: ohne Liste der Profile ist auch sie gesperrt',
        "const needsDraft = (page: Page) => page !== 'list' && page !== 'commissioning';",
        "const needsDraft = (page: Page) => page !== 'list';",
      ],
      [
        'Inbetriebnahme: eine Berichtigung gilt als gespeichert',
        "page: 'check' }, content, true);",
        "page: 'check' }, content);",
      ],
      [
        'Inbetriebnahme: berichtigt wird, was im Editor liegt',
        'await api.edit(await readText(api, found.active), changes)',
        'await api.edit(toml, changes)',
      ],
      [
        'Inbetriebnahme: fällt die Steuerung aus, ist auch der Auftrag weg',
        '          sendCommand={sendCommand}\n          status={service}',
        '          sendCommand={sendCommand}\n          status={status}',
      ],
      [
        'Profil: was an den gesperrten Tasten fehlt, steht nicht da',
        'detail={needsDraft(id) && opened === 0 ? de.configuration.chooseFirst : undefined}',
        'detail={undefined}',
      ],
      [
        'Berichtigungen ersetzen, was noch niemand gespeichert hat, ohne eine Frage',
        'toml === stored.text ? void ask(() => correct(changes)) : setCorrecting(changes)',
        'void ask(() => correct(changes))',
      ],
      [
        'Nach „Aufgeben“ kommt trotzdem keine Berichtigung',
        '            void ask(() => correct(correcting));\n',
        '',
      ],
    ],
  },
  {
    file: 'features/profile/names.ts',
    tests: ['configuration-view'],
    faults: [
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
    ],
  },
  {
    file: 'features/profile/diff.ts',
    tests: ['line-diff', 'configuration-view'],
    faults: [
      [
        'Unterschied: eine neue Zeile macht aus jeder danach zwei',
        '(common[at + width + 1] ?? 0) + 1',
        '0',
      ],
      [
        'Unterschied: zwei lange Texte halten den Browser auf',
        'const mostPairs = 4_000_000;',
        'const mostPairs = 400_000_000;',
      ],
      [
        'Unterschied: neu und alt sind vertauscht',
        'const added = (line: string) => `+ ${line}`;',
        'const added = (line: string) => `- ${line}`;',
      ],
    ],
  },
  {
    file: 'features/profile/warnings.ts',
    tests: ['configuration-view'],
    faults: [
      [
        'Profil: eine bestätigte Warnung genügt für alle',
        '!warning.confirmed && !read.includes(warning.id)',
        '!warning.confirmed && read.length === 0',
      ],
      [
        'Profil: was schon bestätigt ist, verlangt die Seite noch einmal',
        '!warning.confirmed && !read.includes(warning.id)',
        '!read.includes(warning.id)',
      ],
      [
        'Profil: ob es dieselbe Maschine ist, muss niemand sagen',
        '? isSameMachine === null\n',
        '? false\n',
      ],
      ['Profil: auch ein ungültiges lässt sich aktivieren', '    validation.valid &&\n', ''],
    ],
  },
  {
    file: 'features/profile/check-page.tsx',
    tests: ['configuration-view'],
    faults: [
      [
        'Wessen Nullpunkte danach gelten, steht nirgends',
        'validation.machine === null || identity !== undefined ? null : (',
        'validation.machine === null || validation.valid ? null : (',
      ],
      [
        'Was die Maschine schon hat, steht da, bevor jemand sagt, welche es ist',
        'validation.machine === null || identity !== undefined ? null : (',
        'validation.machine === null ? null : (',
      ],
      [
        'Eine unlesbare Werkzeugtabelle sieht aus wie eine leere',
        '      ? texts.machineToolsUnknown\n',
        '      ? interpolate(texts.machineTools, { count: 0 })\n',
      ],
      [
        'Eine neue Maschine heißt eingerichtet',
        '  if (isNew) return interpolate(texts.machineIsNew, { name });\n',
        '',
      ],
      ['Profil: „1 Werkzeuge“', 'tools === 1\n', 'tools === -1\n'],
      [
        'Profil: dass es schon Nachweise gibt, steht nirgends',
        'proofs === 0 ? []',
        'proofs !== 0 ? []',
      ],
      [
        'Profil: neben der Taste steht nicht, welches gilt',
        '      <p className="hint">{inForce}</p>\n      <div',
        '      <div',
      ],
      [
        'Profil: was schon gilt, lässt sich noch einmal aktivieren',
        'isBusy || props.isInForce || !canActivate',
        'isBusy || !canActivate',
      ],
      [
        'Profil: weiß niemand, womit es aktiviert ist, heißt es „keine Abweichung“',
        'diff === null ? de.configuration.unknownDiff : de.configuration.noDiff',
        'de.configuration.noDiff',
      ],
      [
        'Profil: die Taste sagt nicht, welches aktiv wird',
        'interpolate(de.configuration.apply, { name })',
        "interpolate(de.configuration.apply, { name: '' })",
      ],
      [
        'Profil: eine Bestätigung lässt sich nicht zurücknehmen',
        'onRead(isRead ? [...rest, id] : rest);',
        'onRead([...rest, id]);',
      ],
      [
        'Profil: „dieselbe Maschine“ und „eine andere“ sind vertauscht',
        "onIsSameMachine(answer === 'same')",
        "onIsSameMachine(answer !== 'same')",
      ],
      [
        'Profil: „eine andere Maschine“ ist schon vorgewählt',
        "isSameMachine === null ? undefined : isSameMachine ? 'same' : 'other'",
        "isSameMachine ? 'same' : 'other'",
      ],
      [
        'Profil: was schon bestätigt ist, steht gar nicht mehr da',
        '{known.length === 0 ? null : (',
        '{known.length >= 0 ? null : (',
      ],
      [
        'Profil: eine gelesene Warnung sieht aus wie eine ungelesene',
        'isSet={read.includes(id)}',
        'isSet={false}',
      ],
      [
        'Profil: was fehlt, steht bei der falschen Seite',
        'pageOf(problem.path) === page',
        'pageOf(problem.path) !== page',
      ],
      [
        'Profil: die Meldung führt immer auf die erste Seite',
        'onClick={() => onPage(page)}',
        "onClick={() => onPage('machine')}",
      ],
      [
        'Profil: während der Prüfung steht da, es sei noch nichts geprüft und nichts unterwegs',
        'disabled={isBusy} onClick={props.onCheckAgain}',
        'onClick={props.onCheckAgain}',
      ],
    ],
  },
  {
    file: 'features/profile/use-profile-form.ts',
    tests: ['profile-form', 'configuration-view'],
    faults: [
      [
        'Formular: zwei Änderungen beginnen beide mit dem alten Text',
        'queue.current = queue.current.then(async () => {',
        'queue.current = Promise.resolve().then(async () => {',
      ],
      [
        'Formular: eine späte Antwort landet in einem anderen Profil',
        '          if (mine !== opened.current) return;\n          latest',
        '          latest',
      ],
      [
        'Formular: eine wartende Änderung landet in einem anderen Profil',
        '        if (mine !== opened.current) return;\n        const from',
        '        const from',
      ],
      [
        'Formular: eine unbrauchbare Zahl bleibt unbemerkt',
        'if (unusable !== undefined) {',
        "if (unusable === '') {",
      ],
      [
        'Formular: was inzwischen weitergetippt ist, geht verloren',
        'if (now[path] === before[path]) delete now[path];',
        'delete now[path];',
      ],
      [
        'Formular: „Zurücknehmen“ nimmt nichts zurück',
        '    latest.current.text = last;\n    latest.current.onText(last, false);\n',
        '',
      ],
      [
        'Formular: „Zurücknehmen“ gibt es nicht',
        '          if (changes.length > 0 && edit.content !== from) remember([...past.current, from]);\n',
        '',
      ],
      [
        'Formular: bevor der Text gelesen ist, stehen leere Felder da',
        'const isRead = answer !== null && answer.content === text;',
        'const isRead = answer !== undefined;',
      ],
      [
        'Formular: fehlt ein ganzer Abschnitt, sieht kein Feld darin so aus',
        '(problem.path === path || isBelow(path, problem.path))',
        'problem.path === path',
      ],
      [
        'Formular: was fehlt, gilt als falsch',
        'problem.found === missing && (problem.path',
        "problem.found === '' && (problem.path",
      ],
      [
        'Formular: ein neues Profil beginnt mit leerem Text',
        "api.edit(from === '' ? null : from, changes)",
        'api.edit(from, changes)',
      ],
      [
        'Formular: kann der Service etwas nicht eintragen, erfährt es niemand',
        '          latest.current.onProblem(message || de.localErrors.invalidServiceResponse);\n',
        '          void message;\n',
      ],
      [
        'Formular: das leere Profil gilt schon als geändert',
        "const isBlank = from === '' && changes.length === 0;",
        'const isBlank = false;',
      ],
      [
        'Formular: „Zurücknehmen“ wartet nicht auf die Zahl, die noch unterwegs ist',
        '  const takeBackOne = useCallback(async () => {\n    await queue.current;\n',
        '  const takeBackOne = useCallback(async () => {\n',
      ],
      [
        'Formular: „Zurücknehmen“ lässt Unbrauchbares stehen und nimmt die Änderung davor',
        '    if (Object.keys(latest.current.typed).length > 0) {\n      latest.current.typed = {};\n      setTyped({});\n      return;\n    }\n',
        '',
      ],
      [
        'Formular: kam die Zahl im selben Augenblick an, steht sie nach dem Zurücknehmen noch da',
        '    await calculate([]);\n  }, [calculate, remember]);',
        '  }, [calculate, remember]);',
      ],
      [
        'Formular: Pulszeiten stehen in der Meldung in Nanosekunden',
        "  if (!path.endsWith('_ns')) return interpolate(de.profile.wrong, { expected, message });\n",
        "  if (path !== '') return interpolate(de.profile.wrong, { expected, message });\n",
      ],
      [
        'Formular: Pulszeiten sind in der Meldung tausendmal so lang',
        'formatMillimetres(Number(number) / 1000)',
        'formatMillimetres(Number(number))',
      ],
    ],
  },
  {
    file: 'features/profile/fields.tsx',
    tests: ['profile-form'],
    faults: [
      [
        'Formular: ein neuer Eingang beginnt als Schließer',
        "terminal?.contact ?? 'normally_closed'",
        "terminal?.contact ?? 'normally_open'",
      ],
      [
        'Formular: ein leeres Feld trägt eine Null ein',
        "if (text.trim() === '') form.apply([{ path, value: null }], [path]);",
        "if (text.trim() === '') form.apply([{ path, value: 0 }], [path]);",
      ],
      [
        'Formular: eine leere Klemme ist die Klemme 0',
        "if (text.trim() === '') form.apply([{ path, value: null }], [at]);",
        "if (text.trim() === '') write({ number: 0 });",
      ],
      [
        'Formular: einen halben Kanal gibt es',
        '(!isWhole || Number.isInteger(number))',
        '(isWhole || !isWhole)',
      ],
      [
        'Formular: Mikrosekunden stehen als Nanosekunden im Profil',
        'Math.round(number * perUnit)',
        'Math.round(number)',
      ],
      [
        'Formular: das Feld zeigt Nanosekunden',
        'numberText(valueAt(form.values, path), perUnit)',
        'numberText(valueAt(form.values, path))',
      ],
      [
        'Formular: eine neue Zahl hängt sich an die alte',
        '        if (!wasActive.current) event.currentTarget.select();\n',
        '',
      ],
      [
        'Formular: eine unbrauchbare Zahl sieht aus wie eine gute',
        "data-state={isUnusable ? 'wrong' : state}",
        'data-state={state}',
      ],
      [
        'Formular: was fehlt, hat kein Wort',
        "placeholder={state === 'missing' ? de.profile.stillMissing : undefined}",
        'placeholder={undefined}',
      ],
      [
        'Formular: eine andere Nummer macht aus dem Schließer einen Öffner',
        'contact: change.contact ?? contact',
        "contact: change.contact ?? 'normally_closed'",
      ],
      [
        'Formular: eine andere Nummer vergisst die Umkehrung',
        'inverted: change.inverted ?? inverted',
        'inverted: change.inverted ?? false',
      ],
      [
        'Formular: ein unverändertes Feld zählt als Änderung',
        '    if (typed === value) form.forget(name);\n    else onDone(typed);\n',
        '    onDone(typed);\n',
      ],
      [
        'Formular: dieselbe Wahl noch einmal zählt als Änderung',
        'if (next === undefined || chosen === String(value)) return;',
        'if (next === undefined) return;',
      ],
      [
        'Formular: „unbekannt“ steht als Wort im Profil',
        'next === clear ? null : typed(next)',
        'typed(next)',
      ],
      [
        'Formular: „nein“ steht als Wort im Profil',
        "value === 'true' ? true : value === 'false' ? false : value",
        'value',
      ],
      [
        'Formular: beim Verlassen gilt nichts',
        '        wasActive.current = false;\n        finish();\n',
        '        wasActive.current = false;\n',
      ],
      [
        'Formular: kein Feld erklärt sich',
        'onFocus={() => explain(path)}',
        'onFocus={() => undefined}',
      ],
      [
        'Formular: „24.000“ U/min sind 24',
        '(isAmbiguous(text) ? Number.NaN : parseNumber(text))',
        'parseNumber(text)',
      ],
    ],
  },
  {
    file: 'features/profile/pages.tsx',
    tests: ['profile-form'],
    faults: [
      [
        'Formular: im Simulator bleibt der Not-Aus einer Karte stehen',
        "['controller.board', 'controller.ip', 'safety']",
        "['controller.board', 'controller.ip']",
      ],
      [
        'Formular: im Simulator bleiben die Antriebe stehen',
        'axes.flatMap((axis) => [`axes.${axis}.drive`, `axes.${axis}.switches`])',
        'axes.map((axis) => `axes.${axis}.switches`)',
      ],
      [
        'Formular: an einer neuen Karte hat keine Achse einen Antrieb',
        "axes.map((axis) => ({ path: `axes.${axis}.drive.type`, value: 'step_dir' }))",
        '[]',
      ],
      [
        'Formular: ohne Schalter bleibt die Suche nach ihm stehen',
        "['sequence', 'direction', 'velocity_mm_min', 'backoff_mm']",
        "['sequence']",
      ],
      [
        'Formular: eine Marke gibt es auch mit Schalter',
        "only(numbers('homing.at_mm', { unit: unit.mm }), isManual)",
        "only(numbers('homing.at_mm', { unit: unit.mm }), () => true)",
      ],
      [
        'Formular: die jetzige Stelle gibt es auch ohne Referenz',
        '      disabled={here === null}\n',
        '',
      ],
      [
        'Formular: die jetzige Stelle steht ungerundet im Profil',
        'Math.round(here[axis] * 1000) / 1000',
        'here[axis]',
      ],
      [
        'Formular: jede Karte hat Klemmen mit Namen',
        'board === null ? [] : (namedOutputs[board] ?? [])',
        "board === null ? [] : ['spinena', 'spindir']",
      ],
      [
        'Formular: ein Abschnitt lässt sich nicht wieder entfernen',
        '                  ? [{ path, value: null }]\n',
        '                  ? []\n',
      ],
      [
        'Formular: beim Parken fehlt, dass die Spindel leer sein muss',
        '        begins={{ max_tool_mm: 0 }}\n',
        '',
      ],
      [
        'Formular: dass niemand Z ohne Strom geprüft hat, sieht aus wie „nein“',
        'clear="unknown"',
        'clear="false"',
      ],
      [
        'Formular: „Berechnen“ trägt bei der falschen Achse ein',
        "const path = axisPath(calculates, 'drive.steps_per_mm');",
        "const path = axisPath('x', 'drive.steps_per_mm');",
      ],
    ],
  },
  {
    file: 'features/profile/form.tsx',
    tests: ['profile-form'],
    faults: [
      [
        'Formular: wie weit eine Seite ist, sagt nur die Farbe',
        'aria-label={`${de.profile.pages[id]}, ${de.profile.pageState[state]}`}',
        'aria-label={de.profile.pages[id]}',
      ],
      [
        'Profil: eine fremde Karte fällt nicht auf',
        "detected.fits === false ? 'danger' : undefined",
        'undefined',
      ],
      [
        'Formular: was an keinem Feld hängt, steht nirgends',
        '{wrong.length === 0 ? null : (',
        '{wrong.length >= 0 ? null : (',
      ],
      [
        'Formular: zu einem unlesbaren Text stehen leere Felder da',
        '{form.unreadable !== null ? (',
        "{form.unreadable === '' ? (",
      ],
      ['Formular: „Weiter“ überspringt eine Seite', 'formPages[index + 1]', 'formPages[index + 2]'],
      [
        'Formular: nach der letzten Seite geht es nicht zur Prüfung',
        'next === undefined ? onCheck() : onPage(next)',
        'onPage(next ?? page)',
      ],
      [
        'Formular: „gespeichert“ steht auch neben einer Zahl, die noch im Feld steht',
        '{isStored && Object.keys(form.typed).length === 0',
        '{isStored',
      ],
      [
        'Formular: warum „24.000“ nicht zählt, steht nicht da',
        '  const unclear = Object.values(form.typed).find(isAmbiguous);\n',
        '  const unclear = [].find(isAmbiguous);\n',
      ],
    ],
  },
  {
    file: 'features/profile/form-pages.ts',
    tests: ['profile-form'],
    faults: [
      [
        'Formular: eine Seite mit einem Fehler heißt fertig',
        "if (here.length === 0) return 'done';",
        "if (here.length < 2) return 'done';",
      ],
      [
        'Formular: im Simulator fehlen angeblich die Antriebe',
        '!hasCard(form.values)',
        'hasCard(form.values)',
      ],
      [
        'Formular: falsch und fehlend sehen gleich aus',
        "here.every(isMissing) ? 'missing' : 'wrong'",
        "here.some(isMissing) ? 'missing' : 'wrong'",
      ],
    ],
  },
  {
    file: 'features/profile/steps-dialog.tsx',
    tests: ['profile-form'],
    faults: [
      [
        'Schritte je mm: die Steigung 0 ergibt unendlich viele',
        'Number.isFinite(steps) && steps > 0',
        'steps > 0',
      ],
      [
        'Schritte je mm: eine negative Steigung zählt',
        'Number.isFinite(steps) && steps > 0',
        'Number.isFinite(steps)',
      ],
      [
        'Schritte je mm: die Übersetzung zählt nicht',
        'parseNumber(pulses) * parseNumber(ratio)',
        'parseNumber(pulses)',
      ],
    ],
  },
  {
    file: 'features/profile/labels.ts',
    tests: ['profile-form'],
    faults: [
      [
        'Profil: eine Meldung sagt nicht, ob sie den Taster oder den Messtaster meint',
        'known.startsWith(`${at}.`)',
        'known === at',
      ],
      [
        'Profil: eine Meldung sagt nicht, welche Achse sie meint',
        'return owner === undefined ? name : `${owner}: ${name}`;',
        'return isAxis || owner === undefined ? name : `${owner}: ${name}`;',
      ],
    ],
  },
  {
    file: 'features/commissioning/commissioning.tsx',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: ist alles fertig, zeigt nichts auf „Prüfen beenden“',
        "tone={isOver ? 'primary' : undefined}",
        'tone={undefined}',
      ],
      [
        'Inbetriebnahme: „Prüfen beenden“ sticht hervor, bevor etwas fertig ist',
        "tone={isOver ? 'primary' : undefined}",
        'tone="primary"',
      ],
      [
        'Inbetriebnahme: ist das andere Gerät weg, lässt sich hier noch etwas übergehen',
        'current?.can_skip && !isOver ? (',
        'current?.can_skip ? (',
      ],
      [
        'Inbetriebnahme: mitten im Prüfen wird schon ein Entwurf daraus',
        '        disabled={isBusy || isChecking}\n        onClick={() => onCorrect(',
        '        disabled={isBusy}\n        onClick={() => onCorrect(',
      ],
      [
        'Inbetriebnahme: warum noch kein Entwurf daraus wird, steht nirgends',
        '{isChecking ? texts.correctionsLater : texts.correctionsText}',
        '{texts.correctionsText}',
      ],
      [
        'Inbetriebnahme: verworfen wird etwas anderes',
        'onClick={() => onDiscard(proof)}',
        'onClick={() => onDiscard(proofs[proofs.length - 1]!)}',
      ],
      [
        'Inbetriebnahme: was zusammengehört, steht einzeln da',
        'const proofs = [...new Set(corrections.map(({ proof }) => proof))];',
        'const proofs = corrections.map(({ proof }) => proof);',
      ],
      [
        'Inbetriebnahme: zu jedem Punkt stehen alle Berichtigungen da',
        '                .filter((correction) => correction.proof === proof)\n',
        '',
      ],
      [
        'Inbetriebnahme: beginnt, ohne dass dasteht, wer prüft',
        "                        by.trim() === '' ||\n                        blocker !== null ||\n",
        '                        blocker !== null ||\n',
      ],
      [
        'Inbetriebnahme: eine fertige Seite verschwindet, bevor jemand das Ergebnis sieht',
        '    setChosen(page);\n',
        '',
      ],
      [
        'Inbetriebnahme: beginnt angeblich, während die Steuerung noch startet',
        'machine === null ? texts.notReady : blockerOf(page, state, isOn)',
        'blockerOf(page, state, isOn)',
      ],
      [
        'Inbetriebnahme: eine Seite geht auf, bevor die davor fertig ist',
        '  if (missing !== undefined) {\n',
        "  if (missing !== undefined && page === 'card') {\n",
      ],
      [
        'Inbetriebnahme: Schalter und Drähte sind auch unter Strom dran',
        'return isOn ? de.commissioning.mustBeOff : null;',
        'return null;',
      ],
      [
        'Inbetriebnahme: dass zum Fahren der Strom fehlt, steht nirgends',
        "return isOn || page === 'drives' || page === 'homing' ? null : de.commissioning.mustBeOn;",
        'return null;',
      ],
      [
        'Inbetriebnahme: zeigt eine andere Seite als die, auf der der Service wartet',
        'running?.page ?? chosen ?? state.next',
        'chosen ?? running?.page ?? state.next',
      ],
      [
        'Inbetriebnahme: wer prüft, kann die Seite wechseln',
        "state.pages[id] === 'absent' || running !== null",
        "state.pages[id] === 'absent'",
      ],
      [
        'Inbetriebnahme: übergehen lässt sich auch ein Schalter',
        ') : item.can_skip ? (',
        ") : item.id !== '' ? (",
      ],
      [
        'Inbetriebnahme: was veraltet ist, zählt als nachgewiesen',
        "state === 'proven' || state === 'skipped'",
        "state !== 'open'",
      ],
      [
        'Inbetriebnahme: neue Nachweise sind erst nach dem Neuladen zu sehen',
        '  }, [key, sendCommand]);',
        '  }, [sendCommand]);',
      ],
      [
        'Inbetriebnahme: eine alte Antwort ersetzt die neue',
        'if (isCurrent && isCommissioningDocument(data)) setDocument(data);',
        'if (isCommissioningDocument(data)) setDocument(data);',
      ],
      [
        'Inbetriebnahme: einschalten geht vor den Nachweisen',
        '            isInside ||\n            missingBeforePower(machine).length > 0\n',
        '            isInside\n',
      ],
      [
        'Inbetriebnahme: die Referenzfahrt schlägt alle Achsen vor',
        "page === 'homing' && axis !== null ? axis : 'all'",
        "'all'",
      ],
      [
        'Inbetriebnahme: die Tasten gehören immer zur ersten Achse',
        'const upcoming = current ?? open.find(({ waits }) => !waits) ?? items[0];',
        'const upcoming = items[0];',
      ],
      [
        'Inbetriebnahme: was offen ist, nennt noch das Ergebnis von davor',
        "item.state === 'open' || item.result === null ? null",
        'item.result === null ? null',
      ],
      [
        'Inbetriebnahme: Fahrtasten stehen auch auf der Seite „Antriebe“',
        '{drives && axis !== null ? (',
        '{axis !== null ? (',
      ],
      [
        'Inbetriebnahme: dieselbe Berichtigung lässt sich zweimal verlangen',
        '        disabled={isBusy || isChecking}\n        onClick={() => onCorrect(',
        '        disabled={isChecking}\n        onClick={() => onCorrect(',
      ],
      [
        'Inbetriebnahme: auch die Karte lässt sich angeblich noch einmal prüfen',
        "{item.id === 'card' || stateOf(item) === 'waiting' ? null",
        "{stateOf(item) === 'waiting' ? null",
      ],
      [
        'Inbetriebnahme: ist alles nachgewiesen, sagt es niemand',
        '{state.next === null ? (',
        '{state.next !== null && state.revision < 0 ? (',
      ],
      [
        'Inbetriebnahme: „Maschine ausschalten“ bewirkt nichts',
        "onStop={() => send('machine.disable', {})}",
        'onStop={() => undefined}',
      ],
      [
        'Inbetriebnahme: wer prüft, steht nicht im Auftrag',
        '      by: by.trim(),\n      ...(proof',
        "      by: 'jemand',\n      ...(proof",
      ],
      [
        'Inbetriebnahme: „Noch einmal“ meint die ganze Seite',
        '      ...(proof === undefined ? {} : { proof }),\n',
        '      ...(proof === undefined ? {} : {}),\n',
      ],
      [
        'Inbetriebnahme: die Axe heißt beim Übergehen anders',
        "send('commissioning.skip', { proof: skipping, by: by.trim(), reason });",
        "send('commissioning.skip', { proof: 'cable', by: by.trim(), reason });",
      ],
      [
        'Inbetriebnahme: die Tasten gehören einer Achse, zu der schon eine Berichtigung wartet',
        'open.find(({ waits }) => !waits) ?? items[0];',
        'open[0] ?? items[0];',
      ],
      [
        'Inbetriebnahme: zur Fahrt auf einen Schalter fehlen die Fahrtasten',
        '    withSetupMode.includes(page) || (upcoming !== undefined && isDriveOntoSwitch(upcoming.id));',
        '    withSetupMode.includes(page);',
      ],
      [
        'Inbetriebnahme: warum der Service etwas ablehnt, steht nicht auf der Seite',
        "      if (response.status === 'rejected') setRefusal(rejectionText(response));\n",
        '',
      ],
      [
        'Inbetriebnahme: eine alte Ablehnung bleibt neben dem nächsten Auftrag stehen',
        '    async (action, params) => {\n      setRefusal(null);\n',
        '    async (action, params) => {\n',
      ],
      [
        'Inbetriebnahme: warum ein Schritt nicht geht, sieht niemand',
        'const setupMode = useSetupMode(machine, tell);',
        'const setupMode = useSetupMode(machine, sendCommand);',
      ],
      [
        'Inbetriebnahme: „Alles ist nachgewiesen“ steht neben einer Berichtigung',
        'document === null || document.corrections.length > 0 ? null : (',
        'document === null ? null : (',
      ],
      [
        'Inbetriebnahme: „Noch einmal“ nimmt ohne Frage jedes Ergebnis weg',
        'onRepeat={(item) => (isDone(item) ? setDoubting(item.id) : begin(item.id))}',
        'onRepeat={(item) => begin(item.id)}',
      ],
      [
        'Inbetriebnahme: auch mit Ja beginnt die neue Prüfung nicht',
        '            begin(doubting);\n',
        '',
      ],
      [
        'Inbetriebnahme: wer Drähte abzieht, sieht „Maschine einschalten“',
        '            isOn ||\n            isInside ||\n',
        '            isOn ||\n',
      ],
      [
        'Inbetriebnahme: warum sich nicht einschalten lässt, steht nicht da',
        '            isInside\n              ? texts.someoneInside\n              : ',
        '            ',
      ],
      [
        'Inbetriebnahme: vom Endschalter kommt hier niemand herunter',
        '{axesOnLimit(machine?.io).length > 0 ? (',
        '{false ? (',
      ],
      [
        'Inbetriebnahme: beim Wegfahren steht nicht da, dass die Richtung unbekannt ist',
        '          unproven={state.unproven_axes}\n',
        '',
      ],
      [
        'Inbetriebnahme: der zweite Druck eines Doppelklicks beginnt die nächste Seite',
        '                        items.length === 0 ||\n                        !isSettled\n',
        '                        items.length === 0\n',
      ],
      [
        'Inbetriebnahme: eine Seite beginnt, auf der nur noch zu berichtigen ist',
        '                        onlyCorrections ||\n',
        '',
      ],
      [
        'Inbetriebnahme: warum es nicht weitergeht, steht nicht da',
        "(onlyCorrections ? texts.onlyCorrections : by.trim() === '' ? texts.whoHint : '')",
        "(by.trim() === '' ? texts.whoHint : '')",
      ],
      [
        'Inbetriebnahme: was zu berichtigen ist, heißt weiter „offen“',
        'texts.states[stateOf(item)]',
        'texts.states[item.state]',
      ],
      [
        'Inbetriebnahme: was nur auf eine Berichtigung wartet, heißt selbst falsch',
        "!waits ? state : corrected.includes(id) ? 'corrected' : 'waiting';",
        "!waits ? state : corrected.length > 0 ? 'corrected' : 'waiting';",
      ],
      [
        'Inbetriebnahme: was auf eine Berichtigung wartet, lässt sich trotzdem jetzt schon prüfen',
        "item.id === 'card' || stateOf(item) === 'waiting' ? null",
        "item.id === 'card' ? null",
      ],
      [
        'Inbetriebnahme: wer gerade prüft, sieht am zweiten Gerät niemand',
        "{running === null ? '' : `${interpolate(texts.runBy, { by: running.by })} · `}",
        "{''}",
      ],
      [
        'Inbetriebnahme: die Nummer auf der Taste geht nicht mit der Antwort mit',
        '                    ...(terminal === undefined ? {} : { terminal }),\n',
        '',
      ],
    ],
  },
  {
    file: 'features/commissioning/task.tsx',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: hat sich eine andere Klemme gemeldet, fragt niemand',
        '  if (other !== null) {\n',
        '  if (other === -1) {\n',
      ],
      [
        'Inbetriebnahme: der Pfeil zeigt immer nach plus',
        "(moved ?? 0) < 0 ? 'minus' : 'plus'",
        "(moved ?? 0) < 0 ? 'plus' : 'plus'",
      ],
      [
        'Inbetriebnahme: die Spindel läuft auf ein Antippen an',
        '      <HoldButton disabled={!canRun || !(wanted > 0)} onHeld={() => onRun(wanted)}>\n        {de.commissioning.runNow}\n      </HoldButton>\n',
        '      <TouchButton disabled={!canRun || !(wanted > 0)} onClick={() => onRun(wanted)}>\n        {de.commissioning.runNow}\n      </TouchButton>\n',
      ],
      [
        'Inbetriebnahme: die Spindel läuft auch ohne Drehzahl an',
        'disabled={!canRun || !(wanted > 0)}',
        'disabled={!canRun}',
      ],
      [
        'Inbetriebnahme: gefragt ist links, und sie läuft rechts',
        "proof === 'spindle.ccw' ? 'ccw' : 'cw'",
        "proof === 'spindle.ccw' ? 'cw' : 'cw'",
      ],
      [
        'Inbetriebnahme: eine negative Länge zählt',
        '!Number.isFinite(value) || value < 0',
        '!Number.isFinite(value)',
      ],
      [
        'Inbetriebnahme: was im Weg steht, sagt niemand',
        '{running.hint === null ? null : (',
        "{running.hint !== '' ? null : (",
      ],
      [
        'Inbetriebnahme: „meldet sich“ und „frei“ sind vertauscht',
        "texts.signal[running.tripped ? 'tripped' : 'free']",
        "texts.signal[running.tripped ? 'free' : 'tripped']",
      ],
      [
        'Inbetriebnahme: die offene Not-Aus-Kette heißt geschlossen',
        "texts.estopChain[running.tripped ? 'open' : 'closed']",
        "texts.estopChain[running.tripped ? 'closed' : 'open']",
      ],
      [
        'Inbetriebnahme: solange der Service wartet, gibt es eine Taste für „erledigt“',
        "  if (step === 'compare') {\n",
        "  if (step === 'compare' || step === 'trip') {\n",
      ],
      [
        'Inbetriebnahme: wie weit die Achse fuhr, steht nirgends',
        '{running.moved_mm === null ? null : (',
        '{running.moved_mm !== 0.5 ? null : (',
      ],
      [
        'Inbetriebnahme: der Auftrag steht auf dem Telefon weit über der Taste',
        "    surface.current?.scrollIntoView({ block: 'nearest' });\n",
        '',
      ],
      [
        'Inbetriebnahme: bei jedem Schritt rollt die Seite unter dem Finger weg',
        "    surface.current?.scrollIntoView({ block: 'nearest' });\n  }, []);\n",
        "    surface.current?.scrollIntoView({ block: 'nearest' });\n  }, [running.step]);\n",
      ],
      [
        'Inbetriebnahme: eine Spindel am Relais fragt nach einer Drehzahl',
        '  const { highest_rpm: highest, is_fixed: isFixed } = speeds;\n',
        '  const { highest_rpm: highest } = speeds;\n  const isFixed = false as boolean;\n',
      ],
      [
        'Inbetriebnahme: vorgeschlagen ist die größte Drehzahl',
        'useState(formatMillimetres(slowest(speeds)))',
        'useState(formatMillimetres(speeds.highest_rpm))',
      ],
      [
        'Inbetriebnahme: unter der kleinsten Drehzahl aus dem Profil ist eine noch kleinere vorgeschlagen',
        'return Math.max(lowest, Math.min(highest, Math.ceil(highest / 1000) * 100));',
        'return Math.min(highest, Math.ceil(highest / 1000) * 100);',
      ],
      [
        'Inbetriebnahme: kam etwas dazwischen, lässt es sich nicht neu beginnen',
        'if (canBeginAgain.includes(kind) && running.hint !== null) {',
        'if (false as boolean) {',
      ],
      [
        'Inbetriebnahme: meldet sich der Schalter am anderen Ende, fragt niemand',
        "if (step === 'answer' && (kind === 'direction' || kind === 'stop') && axis !== null) {",
        "if (step === 'answer' && ['direction'].includes(kind) && axis !== null) {",
      ],
      [
        'Inbetriebnahme: am Not-Aus ist nach einem Schalter gefragt',
        "const label = kind === 'estop' ? texts.isThisWire : texts.isThisSwitch;",
        'const label = texts.isThisSwitch;',
      ],
      [
        'Inbetriebnahme: eine Achse ohne Referenzschalter soll ihren Schalter suchen',
        "isSetByHand: axis !== null && status?.axes?.[axis].homing.method === 'manual',",
        'isSetByHand: false,',
      ],
      [
        'Inbetriebnahme: fällt die Steuerung am Kabel aus, sagt niemand, wie es weitergeht',
        'isControlDown: status === null,',
        'isControlDown: false,',
      ],
      [
        'Inbetriebnahme: gefragt ist nach dem, was eben war, und nicht nach dem, was ist',
        "texts.isInverted[kind][tripped ? 'tripped' : 'free']",
        'texts.isInverted[kind].free',
      ],
      [
        'Inbetriebnahme: auch zu einem Antrieb fragt der Bildschirm nach einem Finger',
        "texts.isInverted[kind][tripped ? 'tripped' : 'free']",
        "texts.isInverted.switch[tripped ? 'tripped' : 'free']",
      ],
      [
        'Inbetriebnahme: ist das andere Gerät weg, lässt sich hier trotzdem antworten',
        "if (proof === null || step === 'abandoned') return null;",
        'if (proof === null) return null;',
      ],
    ],
  },
  {
    file: 'features/commissioning/axis-steps.tsx',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: die Achse fährt ohne Einrichtbetrieb',
        'disabled={!canStep || mode.isMoving}',
        'disabled={mode.isMoving}',
      ],
      [
        'Inbetriebnahme: während eines Schritts geht schon der nächste',
        'disabled={!canStep || mode.isMoving}',
        'disabled={!canStep}',
      ],
      [
        'Inbetriebnahme: beide Tasten fahren nach plus',
        'mode.step(axis, direction, step)',
        "mode.step(axis, 'plus', step)",
      ],
      [
        'Inbetriebnahme: der Einrichtbetrieb lässt sich nicht ausschalten',
        'onClick={mode.isOn ? mode.leave : mode.enter}',
        'onClick={mode.enter}',
      ],
      [
        'Inbetriebnahme: vorgewählt ist ein Zehntel, und niemand sieht die Achse fahren',
        'useState<SetupStep>(1)',
        'useState<SetupStep>(0.1)',
      ],
    ],
  },
  {
    file: 'features/commissioning/direction-sketch.tsx',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: der Pfeil für Y zeigt nach vorn statt nach hinten',
        '{ x: 0, y: -90, z: -90 }',
        '{ x: 0, y: 90, z: -90 }',
      ],
      [
        'Inbetriebnahme: der Pfeil dreht sich bei minus nicht',
        "(direction === 'plus' ? 0 : 180)",
        "(direction === 'plus' ? 0 : 0)",
      ],
    ],
  },
  {
    file: 'features/commissioning/labels.ts',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: welche Klemme gemeint ist, steht nicht da',
        "terminal: item?.terminals[0] ?? ''",
        "terminal: item?.terminals[9] ?? ''",
      ],
      [
        'Inbetriebnahme: welche Achse gemeint ist, steht nicht da',
        "  const name = axis === null ? '' : de.axis[axis];\n",
        "  const name = '';\n",
      ],
      [
        'Inbetriebnahme: welches Ende gemeint ist, steht nicht da',
        "const names = step === 'trip' || step === 'drive' || isBefore;",
        'const names = false;',
      ],
      [
        'Inbetriebnahme: vor welchem Ende sie stehen soll, steht nicht da',
        "const names = step === 'trip' || step === 'drive' || isBefore;",
        "const names = step === 'trip' || step === 'drive';",
      ],
      [
        'Inbetriebnahme: auch zum bloßen Einschalten gehört ein Ende',
        "const isBefore = step === 'switch_on' && proof !== null && isDriveOntoSwitch(proof);",
        "const isBefore = step !== 'trip';",
      ],
      [
        'Inbetriebnahme: er meldet sich wieder, und da steht, er sei frei',
        "const isAnotherQuestion = running.step === 'answer' && running.tripped === true;",
        'const isAnotherQuestion = false;',
      ],
      [
        'Inbetriebnahme: das Ende steht verkehrt herum da',
        "  return side === 'min' ? 'minus' : 'plus';",
        "  return side === 'min' ? 'plus' : 'minus';",
      ],
      [
        'Inbetriebnahme: am Referenzschalter soll die Maschine ausgehen',
        "return proof.endsWith('.home') && kind === 'stop' ? texts.stopHome : texts[kind];",
        'return texts[kind];',
      ],
    ],
  },
  {
    file: 'features/commissioning/skip-dialog.tsx',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: übergehen geht ohne Grund',
        '          disabled={reason.trim().length < 3}\n',
        '',
      ],
    ],
  },
  {
    file: 'features/setup/setup-pad.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Einrichtbetrieb: während eines Schritts geht schon der nächste',
        'canMove={() => canStep && !mode.isMoving}',
        'canMove={() => canStep}',
      ],
      [
        'Einrichtbetrieb: die Tasten sind nie gesperrt',
        'canMove={() => canStep && !mode.isMoving}',
        'canMove={() => !mode.isMoving}',
      ],
      [
        'Einrichtbetrieb: der erste Schritt ist gleich 1 mm',
        'useState<SetupStep>(0.1)',
        'useState<SetupStep>(1)',
      ],
    ],
  },
  {
    file: 'features/setup/use-setup-mode.ts',
    tests: ['setup-view', 'commissioning'],
    faults: [
      [
        'Einrichtbetrieb: bleibt an, wenn jemand weggeht',
        '      if (latest.current.isOn) latest.current.leave();\n',
        '',
      ],
      [
        'Einrichtbetrieb: bietet 10 mm an',
        '[0.01, 0.1, 1] as const',
        '[0.01, 0.1, 1, 10] as const',
      ],
    ],
  },
  {
    file: 'features/setup/parking-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Parken: fährt an eine Stelle, die niemand lesen kann',
        'disabled={!canPark || !isToolKnown || place === null}',
        'disabled={!canPark || !isToolKnown}',
      ],
      [
        'Parken: geht, auch wenn es nicht darf',
        'disabled={!canPark || !isToolKnown || place === null}',
        'disabled={!isToolKnown || place === null}',
      ],
      [
        'Parken: geht, auch wenn niemand weiß, was steckt',
        'disabled={!canPark || !isToolKnown || place === null}',
        'disabled={!canPark || place === null}',
      ],
      [
        'Parken: dass niemand weiß, was steckt, steht nirgends',
        '{isToolKnown ? null : (',
        '{isToolKnown || !canPark || place !== null ? null : (',
      ],
      [
        'Parken: dass kein Werkzeug stecken darf, steht nirgends',
        'place.max_tool_mm === 0',
        'place.max_tool_mm < 0',
      ],
      [
        'Parken: dass X und Y fahren, steht nirgends',
        '{place.x_mm === null || place.y_mm === null ? null : (',
        '{place.x_mm === null || place.y_mm === null || place.z_mm < 0 ? null : (',
      ],
    ],
  },
  {
    file: 'features/setup/leave-limit-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Vom Endschalter weg: dass niemand die Richtung kennt, steht nirgends',
        '{unproven.includes(axis) ? (',
        '{unproven.length > 9 ? (',
      ],
    ],
  },
  {
    file: 'views/setup-view.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Einrichtbetrieb: geht ohne Rückfrage an',
        'setupMode.isOn ? setupMode.leave() : setAsksForSetup(true)',
        'setupMode.isOn ? setupMode.leave() : setupMode.enter()',
      ],
      [
        'Einrichtbetrieb: ist ohne Referenz nicht zu finden',
        ') : setupMode.isOn || !isHomed ? (',
        ') : setupMode.isOn ? (',
      ],
      [
        'Einschalten geht vor den Nachweisen',
        'disabled={!availability.enable || missingProofs.length > 0 || isInside}',
        'disabled={!availability.enable || isInside}',
      ],
      [
        'Parken: steht auch ohne Parkstelle da',
        ') : status?.parking === null ? null : (',
        ') : status === null ? null : (',
      ],
      [
        'Parken: nach einem abgebrochenen Wechsel gilt das Werkzeug als bekannt',
        'status?.tool?.confirmed === true && status.tool.doubtful_numbers.length === 0',
        'status?.tool?.confirmed === true',
      ],
      [
        'Vom Endschalter weg: der Dialog erfährt nicht, welche Richtung unbekannt ist',
        '          unproven={status?.commissioning?.unproven_axes}\n',
        '',
      ],
      [
        'Vom Endschalter weg: die Taste ist immer da',
        '{axesOnLimit(status?.io).length > 0 && !setupMode.isOn ? (',
        '{axesOnLimit(status?.io).length >= 0 && !setupMode.isOn ? (',
      ],
      [
        'Einschalten geht, während an einem anderen Gerät jemand Drähte abzieht',
        'disabled={!availability.enable || missingProofs.length > 0 || isInside}',
        'disabled={!availability.enable || missingProofs.length > 0}',
      ],
      [
        'Warum niemand einschalten kann, steht nicht da, solange jemand prüft',
        '            isInside\n              ? de.setup.someoneInside\n              : ',
        '            ',
      ],
      [
        'Vom Endschalter weg geht es, während jemand Drähte abzieht',
        'disabled={!availability.leaveLimit || isInside}',
        'disabled={!availability.leaveLimit}',
      ],
    ],
  },
  {
    file: 'views/diagnostics-view.tsx',
    tests: ['diagnostics-view'],
    faults: [
      [
        'Klemmen: eine ausgelöste sieht aus wie eine ruhige',
        "current === isClosed ? 'normal' : 'notable'",
        "current === isClosed ? 'normal' : 'normal'",
      ],
      [
        'Klemmen: „Strom“ und „kein Strom“ sind vertauscht',
        'current ? de.diagnostics.terminalCurrent : de.diagnostics.terminalNoCurrent',
        'current ? de.diagnostics.terminalNoCurrent : de.diagnostics.terminalCurrent',
      ],
    ],
  },
  {
    file: 'state/commissioning.ts',
    tests: ['action-availability', 'setup-view'],
    faults: [
      [
        'Inbetriebnahme: auch im Simulator lässt sich nichts einschalten',
        'if (!state?.required) return [];',
        'if (state === undefined) return [];',
      ],
      [
        'Inbetriebnahme: ein nicht geprüfter Schalter hindert niemanden am Einschalten',
        "['card', 'estop', 'switches']",
        "['card', 'estop']",
      ],
      [
        'Jede laufende Prüfung sperrt das Einschalten',
        'return running != null && withoutPower.includes(running.page);',
        'return running != null;',
      ],
    ],
  },
  {
    file: 'state/remembered.ts',
    tests: ['commissioning'],
    faults: [
      [
        'Inbetriebnahme: wer prüft, ist jedes Mal neu einzugeben',
        '    localStorage.setItem(key, text);\n',
        '    void [key, text];\n',
      ],
    ],
  },
  {
    file: 'state/action-availability.ts',
    tests: ['action-availability'],
    faults: [['Parken: geht ohne Stelle im Profil', ' && status?.parking != null', '']],
  },
  {
    file: 'state/machine-view.ts',
    tests: ['frame'],
    faults: [
      [
        'Zustandsfeld: dass jemand in die Maschine fasst, steht nur an seinem Gerät',
        'isSomebodyInside(status) ? de.someoneInside : null',
        'null',
      ],
      [
        'Zustandsfeld: drückt jemand einen Endschalter, heißt es nur „Endschalter ausgelöst“',
        "const obstacle = inside ?? (kind === 'off' ? onLimitText(status) : null);",
        "const obstacle = (kind === 'off' ? onLimitText(status) : null) ?? inside;",
      ],
      [
        'Zustandsfeld: vor den Nachweisen heißt es „Maschine einschalten“',
        'missingBeforePower(status).length > 0',
        'missingBeforePower(status).length > 9',
      ],
      [
        'Zustandsfeld: Einrichtbetrieb sieht aus wie „bereit“',
        "  setup: 'caution',",
        "  setup: 'neutral',",
      ],
    ],
  },
  {
    file: 'api/commissioning.ts',
    tests: ['protocol'],
    faults: [
      [
        'Nachweise: ein unbekannter Stand zählt',
        "    ['open', 'proven', 'outdated', 'skipped'].includes(String(value.state)) &&\n",
        '',
      ],
      [
        'Nachweise: eine Berichtigung ohne Wert zählt',
        "    ['number', 'boolean', 'string'].includes(typeof value.value) &&\n",
        '',
      ],
      [
        'Nachweise: ob er sich übergehen lässt, ist nicht zu lesen, und es fällt nicht auf',
        "    typeof value.can_skip === 'boolean' &&\n",
        '',
      ],
      [
        'Ein Ende, das es nicht gibt, gilt als eines',
        "    (value.side === null || value.side === 'min' || value.side === 'max') &&\n",
        '',
      ],
      [
        'Die Nachweise kommen an, ohne dass jemand die Drehzahlen kennt',
        "    typeof value.spindle.is_fixed === 'boolean'\n",
        '    true\n',
      ],
    ],
  },
  {
    file: 'api/profile-api.ts',
    tests: ['profile-api'],
    faults: [
      [
        'Profil: der geprüfte Text geht nicht an den Service',
        'JSON.stringify({ v: 1, content, confirmed, ...answer })',
        "JSON.stringify({ v: 1, content: '', confirmed, ...answer })",
      ],
      [
        'Profil: ob es dieselbe Maschine ist, erfährt der Service nicht',
        '{ same_machine: sameMachine }',
        '{}',
      ],
      [
        'Profil: eine halbe Antwort zum Ausfüllen zählt',
        "    typeof value.content === 'string' &&\n    isRecord(value.values) &&\n",
        '',
      ],
    ],
  },
];
