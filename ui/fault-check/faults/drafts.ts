import type { FaultyFile } from '../faults.ts';

/** Entwürfe, fremde Änderungen und frühere Teile (LP-14). */
export const draftFaults: readonly FaultyFile[] = [
  {
    file: 'views/program-view.tsx',
    tests: ['program-view'],
    faults: [
      [
        '„Nicht gespeichert“ steht da, obwohl noch niemand etwas geändert hat',
        'draft === null || draft.text === draft.original',
        'draft === null',
      ],
      [
        'Hochladen ersetzt ein Programm, ohne zu fragen',
        'if (version !== null) setOverwriting({ name: file.name, version, file });',
        'if (version !== null) void upload(file, version);',
      ],
      [
        'Nach der Rückfrage ersetzt es auch, was danach noch jemand gespeichert hat',
        'upload(file, version));',
        'api.read(target).then((now) => upload(file, now.version)));',
      ],
      [
        'Eine Datei mit Leerzeichen im Namen lässt sich nicht hochladen',
        'if (toProgramName(file.name) === file.name) await upload(chosen, null);',
        'if (true) await upload(chosen, null);',
      ],
      [
        'Warum es einen anderen Namen braucht, steht nirgends',
        'hint={interpolate(de.program.nameRefused, { name: nameless.name })}',
        'hint={undefined}',
      ],
      [
        'Hochgeladen wird unter dem Namen, der nicht geht',
        'void upload({ ...nameless, name: target }, null)',
        'void upload(nameless, null)',
      ],
      [
        'Beim Hochladen steht nicht da, welche Zeile nicht geht',
        'const message = interpolate(de.program.inLine, { line, message: errorMessage(cause) });',
        'const message = errorMessage(cause);',
      ],
      [
        'Gelöscht wird auch, was inzwischen jemand anderes gespeichert hat',
        '        setDoomed({ name: removed, version: present, isNew: true });\n        return;\n',
        '        await api.remove(removed, present);\n',
      ],
      [
        'Zu einem Text, den niemand lesen kann, fehlt beim Löschen die Fassung',
        '(shown ?? unreadable)?.version ?? null',
        'shown?.version ?? null',
      ],
      [
        'Ohne Verbindung gelesen gilt als unlesbar, und gelöscht wird, was niemand kennt',
        'cause instanceof ProgramApiError && cause.status > 0',
        'cause instanceof ProgramApiError',
      ],
      [
        'Was schon jemand gelöscht hat, steht weiter da',
        '      if (!isMissing(cause)) {\n        fail(',
        '      if (cause !== null) {\n        fail(',
      ],
      [
        'In einer anderen Ansicht erfährt niemand, dass nichts gespeichert ist',
        '    onFailure(interpolate(told, { message, name }));\n',
        '',
      ],
      [
        'Auch wer davor steht, bekommt die Meldung, die für woanders gedacht ist',
        'if (isShown.current) return false;',
        "if (isShown.current && name === '') return false;",
      ],
      [
        'In einer anderen Ansicht steht nicht da, was zu tun ist',
        'unseenVersion(cause) === null ? errorMessage(cause) : unseen',
        "unseen === '' ? unseen : errorMessage(cause)",
      ],
      [
        'In einer anderen Ansicht erfährt niemand, dass nichts gelöscht ist',
        'if (!isMissing(cause) && tellElsewhere(notDeleted, changedThere, removed, cause)) return;',
        'if (isMissing(cause) && tellElsewhere(notDeleted, changedThere, removed, cause)) return;',
      ],
      [
        'Kommt danach die Liste, steht nicht mehr da, warum der Text fehlt',
        '        setListError(null);\n',
        '        setListError(null);\n        setReadError(null);\n',
      ],
      [
        'Kommt danach noch ein Text, steht nicht mehr da, dass nichts gespeichert ist',
        '        setReadError(null);\n',
        '        setReadError(null);\n        setError(null);\n',
      ],
      [
        'Warum sich das vorige nicht lesen ließ, steht auch über dem nächsten Programm',
        '        setReadError(null);\n',
        '',
      ],
      [
        'Was beim Hochladen nicht ging, steht noch da, wenn längst etwas anderes gewählt ist',
        '    setError(null);\n  }, []);\n',
        '  }, []);\n',
      ],
      [
        'Dass die Liste fehlt, steht auch noch da, wenn sie wieder da ist',
        '        setListError(null);\n',
        '',
      ],
      [
        'Ging nur die Antwort verloren, gilt der eigene Text als fremd',
        '        unanswered.current = [...unanswered.current, next];\n',
        '',
      ],
      [
        'Nach einer verlorenen Antwort ersetzt es, was jemand anderes gespeichert hat',
        '    if (!own.some(({ text }) => text === there.text)) throw cause;\n',
        '',
      ],
      [
        'Bleibt nach dem Speichern die Liste aus, lässt sich nichts mehr speichern',
        '        return latest.text === saved ? null : rest;\n      });\n      void refreshPrograms();',
        '        return latest.text === saved ? null : rest;\n      });\n      await refreshPrograms();',
      ],
      [
        'Bleibt nach dem Hochladen die Liste aus, lässt sich nichts mehr hochladen',
        'select(file.name);\n      void refreshPrograms();',
        'select(file.name);\n      await refreshPrograms();',
      ],
      ['Wer zweimal speichert, ist sich selbst ein Fremder', '    setSaving(true);\n', ''],
      ['Nach dem Speichern geht „Speichern“ nicht mehr', '      setSaving(false);\n', ''],
      [
        'Dass es inzwischen anders lautet, steht beim Löschen nicht da',
        'doomed.isNew === true ? de.program.deleteChanged : de.program.deleteText',
        'de.program.deleteText',
      ],
      [
        'Wer das Löschen abbricht, sieht weiter den alten Text',
        '        setReadings((count) => count + 1);\n        setDoomed(',
        '        setDoomed(',
      ],
      [
        'Löschen geht, bevor zu sehen ist, was',
        '(shown === null && unreadable?.name !== name)',
        'false',
      ],
      [
        'Was sich nicht lesen lässt, lässt sich auch nicht löschen',
        '(shown === null && unreadable?.name !== name)',
        'shown === null',
      ],
      [
        'Ein spätes Löschen wechselt das gewählte Programm',
        'setSelectedName((current) => (current === removed ? null : current));',
        'setSelectedName(null);',
      ],
      [
        'Hat jemand das Programm gelöscht, lässt sich der Entwurf nicht mehr speichern',
        '    if (!isGone || seen === null) throw cause;\n',
        '    throw cause;\n',
      ],
      [
        'Beim Speichern steht nicht da, welche Zeile nicht geht',
        'if (lineOf(cause) === null) fail(de.program.uploadError, cause);',
        'if (true) fail(de.program.uploadError, cause);',
      ],
      [
        '„Speichern unter“ fragt auch beim eigenen Namen',
        'target === draft.name ? draft.version : null',
        'null',
      ],
      [
        'Wo es zum ersten Mal schneidet, steht nicht da',
        '`${de.program.checkValid} ${firstCutText(firstCut)}`',
        'de.program.checkValid',
      ],
      [
        'Dass es nirgends schneidet, steht nicht da',
        'if (place === null) return de.program.noCut;',
        "if (place === null) return '';",
      ],
      [
        'Zum ersten Schnitt führt kein Knopf',
        '{check.firstCut === null ? null : (',
        '{check.firstCut === null || check.isValid ? null : (',
      ],
      [
        'Im Editor ist nicht zu sehen, wo es zum ersten Mal schneidet',
        'markedLine={check?.firstCut?.line ?? null}',
        'markedLine={null}',
      ],
    ],
  },
  {
    file: 'components/program-editor.tsx',
    tests: ['program-view', 'program-source'],
    faults: [
      [
        'Der Knopf zum ersten Schnitt springt nicht dorthin',
        '    if (jump !== null && field.current !== null) showLine(field.current, jump.line);\n',
        '',
      ],
      [
        'Auf einem Telefon geht die Suche auf, und niemand sieht sie',
        '    field.current?.focus();\n',
        '',
      ],
      [
        'Was die Suche findet, liegt außerhalb des Bildschirms',
        "  area.scrollIntoView({ block: 'nearest' });\n",
        '',
      ],
      ['Der Knopf zum ersten Schnitt geht nur einmal', '  }, [jump]);\n', '  }, [jump?.line]);\n'],
      [
        'In einem flachen Feld liegt die Zeile, zu der es springt, unter dem Rand',
        'Math.min(contextLines, Math.floor(inSight / 2))',
        'contextLines',
      ],
      [
        'Nach dem Prüfen springt der Editor weg von dem, was jemand gerade schreibt',
        '    if (jump !== null && field.current !== null) showLine(field.current, jump.line);\n  }, [jump]);\n',
        '    if (markedLine !== null && field.current !== null) showLine(field.current, markedLine);\n  }, [jump, markedLine]);\n',
      ],
    ],
  },
  {
    file: 'features/program/program-name.ts',
    tests: ['program-name'],
    faults: [
      ['Umlaute verlieren ihr e', "ä: 'ae', ö: 'oe', ü: 'ue'", "ä: 'a', ö: 'o', ü: 'u'"],
      ['Große Umlaute verschwinden', '.replace(/[ÄÖÜ]/g,', '.replace(/[äöü]/g,'],
      ['Ein Akzent trennt das Wort', "    .normalize('NFD')\n", ''],
      [
        'Ein Name, den der Service nimmt, heißt nach dem Hochladen anders',
        '  if (accepted.test(fileName)) return fileName;\n',
        '',
      ],
      ['Ein Leerzeichen am Ende hängt an der Endung', '(?=\\.|$)', '(?=\\.)'],
      ['Ein Name beginnt mit einem Punkt', "    .replace(/^[._-]+/, '')\n", ''],
      ['Ein langer Name verliert seine Endung', 'longest - ending.length', 'longest'],
      ['Aus lauter Zeichen, die nicht gehen, wird kein Name', " || 'programm'", ''],
    ],
  },
  {
    file: 'features/program/save-as-dialog.tsx',
    tests: ['program-view'],
    faults: [
      ['Gespeichert wird unter dem Namen, der nicht geht', 'onSave(stored);', 'onSave(name);'],
      [
        'Wie das Programm dann heißt, steht nicht da',
        "{name === '' || stored === name ? null : (",
        "{name === '' || stored !== name ? null : (",
      ],
    ],
  },
  {
    file: 'state/tab-draft.ts',
    tests: ['tab-draft'],
    faults: [
      [
        'Ein Neuladen verwirft, was noch nicht gespeichert ist',
        'return isDraft(kept) ? kept : null;',
        "return isDraft(kept) && name === '' ? kept : null;",
      ],
      [
        'Ein Entwurf aus einer älteren Fassung zerbricht die Seite',
        'return isDraft(kept) ? kept : null;',
        'return kept as Draft | null;',
      ],
      [
        'Jeder Anschlag schreibt den ganzen Text in den Speicher',
        'window.setTimeout(write, restsForMs)',
        'window.setTimeout(write, 0)',
      ],
      [
        'Wer gleich nach dem Tippen neu lädt, verliert das Letzte',
        "    window.addEventListener('pagehide', write);\n",
        '',
      ],
      [
        'Zerbricht die Seite, fehlt das Letzte',
        '      write(); // Auch wenn die Seite gerade zerbricht.\n',
        '',
      ],
      [
        'Ein verworfener Entwurf ist nach dem Neuladen wieder da',
        'if (draft === null) sessionStorage.removeItem(name);\n    else ',
        'if (draft !== null) ',
      ],
    ],
  },
  {
    file: 'features/program/draft.ts',
    tests: ['tab-draft'],
    faults: [
      [
        'Ein Entwurf ohne Fassung ersetzt, was niemand gesehen hat',
        "(value.version === null || typeof value.version === 'string')",
        'true',
      ],
    ],
  },
  {
    file: 'features/profile/draft.ts',
    tests: ['tab-draft'],
    faults: [
      [
        'Ein halber Entwurf eines Profils öffnet keine Seite',
        '    pages.includes(value.page as Page) &&\n',
        '',
      ],
      [
        'Ein halber Entwurf eines Profils gilt als ganzer',
        '    value.sent.every(isStored) &&\n',
        '',
      ],
    ],
  },
  {
    file: 'api/stored-text.ts',
    tests: ['program-view', 'configuration-view'],
    faults: [
      [
        'Dass sich inzwischen etwas geändert hat, gilt als gewöhnlicher Fehler',
        "reason === isOutdated && typeof version === 'string' ? version : null",
        "reason === isOutdated && typeof version === 'number' ? String(version) : null",
      ],
      [
        'Dass es etwas nicht mehr gibt, gilt als gewöhnlicher Fehler',
        "cause.reason === 'not_found'",
        "cause.reason === 'gone'",
      ],
    ],
  },
  {
    file: 'api/stored-text.ts',
    tests: ['program-api', 'profile-api'],
    faults: [
      [
        'Wer speichert, nennt nicht, was er ersetzt',
        "seen === null ? {} : { 'if-match': seen }",
        '{}',
      ],
      [
        'Zu einem gelesenen Text fehlt die Fassung',
        "return response.headers.get('etag');",
        'return null;',
      ],
    ],
  },
  {
    file: 'api/program-api.ts',
    tests: ['program-api', 'program-view'],
    faults: [
      [
        'Zu einer Ablehnung fehlt die Fassung, die jetzt dort steht',
        '        version: versionOf(response),\n',
        '',
      ],
      ['Der Editor lädt beim Prüfen die ganze Bahn', '/preview?paths=false`', '/preview`'],
      ['Der erste Schnitt kommt im Editor nicht an', 'return document.first_cut;', 'return null;'],
      [
        'Gelöscht wird, ohne zu sagen, welche Fassung',
        "withAccess({ method: 'DELETE', headers: onlyThisVersion(seen), signal }, accessToken)",
        "withAccess({ method: 'DELETE', signal }, accessToken)",
      ],
    ],
  },
  {
    file: 'api/profile-api.ts',
    tests: ['profile-api'],
    faults: [
      [
        'Ein Entwurf eines Profils nennt nicht, was er ersetzt',
        ', ...onlyThisVersion(seen) }',
        ' }',
      ],
      [
        'Ein Entwurf eines Profils wird gelöscht, ohne zu sagen, welche Fassung',
        "{ method: 'DELETE', headers: onlyThisVersion(seen), signal }",
        "{ method: 'DELETE', signal }",
      ],
      [
        'Zu einem abgelehnten Profil fehlt die Fassung, die jetzt dort steht',
        'response.status, versionOf(response))',
        'response.status)',
      ],
    ],
  },
  {
    file: 'views/configuration-view.tsx',
    tests: ['configuration-view'],
    faults: [
      [
        'Profil: gelöscht wird auch, was inzwischen jemand geändert hat',
        'if (present !== null) setDoomed({ name, version: present, isNew: true });',
        'if (present !== null) await api.remove(name, present);',
      ],
      [
        'Profil: dass es inzwischen anders lautet, steht beim Löschen nicht da',
        'doomed.isNew === true ? de.configuration.deleteChanged : de.configuration.deleteText',
        'de.configuration.deleteText',
      ],
      [
        'Profil: was schon jemand gelöscht hat, steht weiter da',
        'else if (!isMissing(cause)) throw cause;',
        'else throw cause;',
      ],
      [
        'Profil: was jemand in diesem Augenblick speichert, meldet niemand verständlich',
        'throw isUnseen ? refuse() : cause;',
        'throw cause;',
      ],
      ['Profil: beim Speichern fehlt, was es ersetzt', 'present?.version ?? null)', 'null)'],
      [
        'Profil: im Expertenmodus ist die Zeile mit dem Fehler nicht zu sehen',
        'faultyLine={validation?.errors.find(({ line }) => line !== null)?.line ?? null}',
        'faultyLine={null}',
      ],
      [
        'Profil: im Expertenmodus lässt sich nichts suchen',
        'showsSearch={showsSearch}',
        'showsSearch={false}',
      ],
    ],
  },
  {
    file: 'features/profile/check-page.tsx',
    tests: ['configuration-view'],
    faults: [
      [
        'Profil: ein Fehler im Text führt in ein Formular, in dem er nicht steht',
        'validation.errors.filter(({ line }) => line !== null)',
        'validation.errors.filter(({ line }) => line === -1)',
      ],
      [
        'Profil: ein Fehler im Text steht zweimal da',
        'validation.errors.filter(({ line }) => line === null)',
        'validation.errors',
      ],
    ],
  },
  {
    file: 'components/other-parts.tsx',
    tests: ['other-parts'],
    faults: [
      [
        'Vergessen ist auch, was noch dasteht',
        'parts.filter((part) => !isStillThere(part))',
        'parts.filter((part) => part.number > 0 || !isStillThere(part))',
      ],
      [
        'Zum Vergessen genügt ein Antippen',
        '      <HoldButton\n        className="other-parts__gone"\n        disabled={isDisabled || gone.length === 0}\n        onHeld={() => onGone(gone.map(({ number }) => number))}\n      >\n        {isMarked ? de.start.othersGone : de.start.allGone}\n      </HoldButton>\n',
        '      <button\n        disabled={isDisabled || gone.length === 0}\n        onClick={() => onGone(gone.map(({ number }) => number))}\n        type="button"\n      >\n        {isMarked ? de.start.othersGone : de.start.allGone}\n      </button>\n',
      ],
      [
        'Wer sich vertippt, kann den Haken nicht wegnehmen',
        '[nameOf(part), !isStillThere(part)]',
        '[nameOf(part), true]',
      ],
      [
        'Was vielleicht sein eigenes Teil ist, gilt als weg',
        'marks.get(nameOf(part)) ?? part.may_be_own',
        'marks.get(nameOf(part)) ?? false',
      ],
      [
        'Warum es schon angekreuzt ist, steht nicht da',
        '{part.may_be_own ? <small>',
        '{part.may_be_own && part.number === 0 ? <small>',
      ],
      [
        'Der Knopf sagt „keines“, obwohl eines noch dasteht',
        'isMarked ? de.start.othersGone : de.start.allGone',
        'isMarked ? de.start.allGone : de.start.allGone',
      ],
      [
        'Nach der nächsten Prüfung gehört der Haken zu einem anderen Teil',
        'return JSON.stringify([program, wcs, region]);',
        'return String(program === wcs && region);',
      ],
      [
        'Zwei Teile desselben Namens sind im Dialog eines',
        'JSON.stringify([program, wcs, region])',
        'JSON.stringify([program, wcs, region && null])',
      ],
      [
        'Genannt ist nur der Anfang des Bereichs',
        '{ from: Math.floor(min_mm), to: Math.ceil(max_mm) }',
        '{ from: Math.floor(min_mm), to: Math.ceil(min_mm) }',
      ],
      [
        'Der Rand des Bereichs fehlt wegen einer Rundung',
        '{ from: Math.floor(min_mm), to: Math.ceil(max_mm) }',
        '{ from: Math.ceil(min_mm), to: Math.floor(max_mm) }',
      ],
      [
        'Eine Reihe über den ganzen Tisch steht angeblich in der Mitte',
        'if (max_mm - min_mm > travel / 2)',
        'if (max_mm - min_mm > travel)',
      ],
      [
        'Stehen alle noch da, lässt sich der Knopf trotzdem halten',
        'isDisabled || gone.length === 0',
        'isDisabled',
      ],
      [
        'Wo zuletzt nur genullt ist, hat angeblich „“ gefräst',
        'program === null ? de.start.lastZeroed : de.start.lastMilled',
        "program === '' ? de.start.lastZeroed : de.start.lastMilled",
      ],
      [
        'Links und rechts sind vertauscht, und er sieht an der falschen Stelle nach',
        'along(region.x, axes.x, left, right)',
        'along(region.x, axes.x, right, left)',
      ],
      [
        'Vorn und hinten sind vertauscht, und er sieht an der falschen Stelle nach',
        'along(region.y, axes.y, front, back)',
        'along(region.y, axes.y, back, front)',
      ],
      [
        'In der Mitte des Tisches steht kein Ort da',
        "join(' ') || de.start.inTheMiddle",
        "join(' ')",
      ],
    ],
  },
  {
    file: 'components/start-dialog.tsx',
    tests: ['other-parts', 'start-dialog'],
    faults: [
      [
        'Nach früheren Teilen fragt es vor jedem Start, und nichts hilft',
        '{check.other_parts.length === 0 ? null : (',
        '{check.other_parts.length >= 0 ? null : (',
      ],
      [
        'Nach dem Vergessen fragt es noch nach denselben',
        "      if (response.status === 'accepted') {\n        checkAgain(mode);\n",
        "      if (response.status === 'accepted') {\n",
      ],
      [
        'Nach jeder Prüfung sind die Haken weg, und der Knopf sagt wieder „keines“',
        '    setConfirmed(new Set());\n    setAttempt(',
        '    setConfirmed(new Set());\n    setMarks(new Map());\n    setAttempt(',
      ],
      [
        'Vergessen lässt sich, bevor jemand gelesen hat, was',
        'isDisabled={starting || !isSettled}',
        'isDisabled={starting}',
      ],
    ],
  },
  {
    file: 'api/program-check.ts',
    tests: ['other-parts'],
    faults: [
      [
        'Ohne Angabe früherer Teile zerbricht der Startdialog',
        '    !Array.isArray(value.other_parts) ||\n    !value.other_parts.every(isOtherPart) ||\n',
        '',
      ],
      [
        'Ohne Angabe, ob es sein eigenes sein kann, gilt ein Teil als fremd',
        "    typeof value.may_be_own === 'boolean'\n",
        '    true\n',
      ],
      [
        'Ein Teil ohne Bereich steht ohne Bereich in der Liste',
        '    isRange(value.region.y) &&\n',
        '',
      ],
    ],
  },
];
