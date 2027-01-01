import type { FaultyFile } from '../faults.ts';

/** Probelauf und „Sicher anfahren“ (ADR-0032). */
export const dryRunFaults: readonly FaultyFile[] = [
  {
    file: 'state/machine-view.ts',
    tests: ['dry-run', 'frame'],
    faults: [
      [
        '„Probelauf“ steht schon da, während Z noch fährt',
        "if (z_lock) return 'dry_run';",
        "if (z_lock || (program?.mode as string) === 'z_locked') return 'dry_run';",
      ],
      [
        'Ein Probelauf heißt „Programm läuft“',
        "  if (z_lock) return 'dry_run';\n",
        "  if (z_lock) return 'program';\n",
      ],
      [
        '„Programm läuft“, während „Sicher anfahren“ erst hinfährt',
        "=== 'z_locked' || isOnTheWay ?",
        "=== 'z_locked' ?",
      ],
      [
        'Nach „Sicher anfahren“ heißt es nie „Programm läuft“',
        "=== 'safe_approach' && program.line === null",
        "=== 'safe_approach'",
      ],
      ['Im Probelauf fehlt, was die Spindel tut', "    case 'dry_run':\n", ''],
      [
        'Ist der Probelauf zu Ende, scheint es schon, als führe Z',
        "  if (activity === 'moving' && status.z_lock) return 'dry_run';\n",
        '',
      ],
      [
        'Steht im Probelauf alles, heißt es trotzdem „X und Y fahren“',
        "return status.activity === 'moving' ?",
        "return status.activity === 'idle' ?",
      ],
      [
        'In der Pause fehlt, dass Z gesperrt ist',
        "  if (kind === 'program_paused') return de.axesHeld.paused;\n",
        '',
      ],
      [
        '„Programm läuft“ steht da, bevor es beginnt',
        "  if (program !== undefined && program.state !== 'active') return 'moving';\n",
        '',
      ],
      [
        'Dass sich die Sperre nicht lesen lässt, sieht aus wie ein Programmlauf',
        "return program?.mode === 'z_locked' ||",
        "return (program?.mode === 'z_locked' && z_lock === null) ||",
      ],
    ],
  },
  {
    file: 'components/position-panel.tsx',
    tests: ['dry-run', 'frame'],
    faults: [
      [
        'Im Probelauf steht das gerechnete Z da wie ein Istwert',
        "axis === 'z' && lock !== null ? (",
        "axis === 'z' && lock !== null && status === null ? (",
      ],
      [
        'Im Probelauf scheinen alle Achsen gesperrt',
        "axis === 'z' && lock !== null ? (",
        'lock !== null ? (',
      ],
      [
        'Über den Istwerten steht im Probelauf nur „mm“',
        ') : lock !== null ? (',
        ') : lock !== null && doubt !== null ? (',
      ],
      [
        'Auf einem kleinen Bildschirm verdeckt der Simulator „nur gerechnet“',
        'isShifted || lock !== null;',
        'isShifted;',
      ],
      [
        'Wo Z wirklich steht, steht falsch da',
        '{ z: formatPosition(lock.machine_mm) }',
        '{ z: formatPosition(status?.position?.machine.z ?? 0) }',
      ],
    ],
  },
  {
    file: 'components/technology-panel.tsx',
    tests: ['dry-run', 'frame'],
    faults: [
      [
        'Im Probelauf steht die Länge des Programms beim falschen Werkzeug',
        'lock === null || lock.program_tool === tool.number ? (',
        'lock === null || tool.number >= 0 ? (',
      ],
      [
        'Warum die Spindel im Probelauf steht, sagt niemand',
        'isHeldBack={status?.z_lock != null}',
        'isHeldBack={status === undefined}',
      ],
      [
        'Die Spindel heißt auch ohne Probelauf gesperrt',
        'isHeldBack={status?.z_lock != null}',
        'isHeldBack={status !== null}',
      ],
      [
        'Ein Programm ohne Werkzeug rechnet mit „T0“',
        '  return number === 0 ? de.technology.noTool : `T${number}`;',
        '  return `T${number}`;',
      ],
    ],
  },
  {
    file: 'components/program-bar.tsx',
    tests: ['dry-run', 'frame'],
    faults: [
      [
        'In der Pause steht nirgends, dass es ein Probelauf ist',
        '{isDryRun ? <span',
        '{isDryRun && program === null ? <span',
      ],
      [
        'Ein nur geprobtes Teil heißt „Fertig“',
        "mode === 'z_locked' && state === 'finished'",
        "mode === 'z_locked' && state === 'loaded'",
      ],
      [
        'Ein gefrästes Teil heißt „Nur geprobt“',
        "mode === 'z_locked' && state === 'finished'",
        "mode !== null && state === 'finished'",
      ],
      [
        'Auf dem Telefon steht nach dem Lauf nicht, wie er ausging',
        "remaining_seconds == null ? 'state' : 'remaining'",
        "remaining_seconds === undefined ? 'state' : 'remaining'",
      ],
      [
        'Ein abgebrochener Probelauf heißt „Nur geprobt“',
        "mode === 'z_locked' && state === 'finished'",
        "mode === 'z_locked' && state !== 'active'",
      ],
    ],
  },
  {
    file: 'app.tsx',
    tests: ['dry-run', 'frame'],
    faults: [
      [
        'Die Kopfzeile erfährt nichts von der Sperre',
        'isDryRun={machine?.z_lock != null}',
        'isDryRun={machine === undefined}',
      ],
      [
        'In der Pause sagt die Kopfzeile nicht mehr, dass es ein Probelauf ist',
        'isDryRun={machine?.z_lock != null}',
        "isDryRun={machine?.z_lock != null && machine.activity === 'program'}",
      ],
    ],
  },
  {
    file: 'components/start-dialog.tsx',
    tests: ['dry-run', 'start-dialog'],
    faults: [
      [
        'Ein Probelauf wird als echter Lauf geprüft',
        "sendCommand('program.check', { mode })",
        "sendCommand('program.check', { mode: 'normal' })",
      ],
      ['Ein Probelauf startet als echter Lauf', 'mode: checkedMode,', "mode: 'normal',"],
      [
        'Eine Prüfung für eine andere Laufart gilt',
        'answer?.mode === mode ? answer : null',
        'answer',
      ],
      [
        '„Sicher anfahren“ fehlt im Startdialog',
        'if (result?.first_cut != null) setCanChoose(true);',
        'if (result?.first_cut === undefined) setCanChoose(true);',
      ],
      [
        'Geht „Sicher anfahren“ nicht, führt kein Weg zurück',
        'if (result?.first_cut != null) setCanChoose(true);',
        'setCanChoose(result?.first_cut != null);',
      ],
      [
        'Noch einmal dieselbe Wahl wirft alle Haken weg',
        'one !== mode && onChoose(one)',
        'onChoose(one)',
      ],
      ['Wohin „Sicher anfahren“ fährt, steht nicht da', '{ place })}</p>', "{ place: '' })}</p>"],
      [
        'X und Y des ersten Schnitts sind vertauscht',
        'x: formatMillimetres(firstCut.x_mm),\n          y: formatMillimetres(firstCut.y_mm),',
        'x: formatMillimetres(firstCut.y_mm),\n          y: formatMillimetres(firstCut.x_mm),',
      ],
      [
        'Vor dem Probelauf warnt niemand vor hohen Spannmitteln',
        '{de.start.dryRunDanger}',
        '{de.start.dryRunText}',
      ],
      [
        'Neben der Tiefe steht nicht, dass Z im Probelauf steht',
        "axis === 'z' && check.mode === 'z_locked' ? (",
        "axis === 'z' && check.mode === 'normal' ? (",
      ],
      [
        'Nach einem abgebrochenen Probelauf gilt das Teil als halb fertig',
        "program?.mode !== 'z_locked' && (",
        'program?.mode !== undefined && (',
      ],
      [
        'Auf der Taste steht nicht, dass zuerst angefahren wird',
        '{de.start.confirm[mode]}',
        '{de.start.confirm.normal}',
      ],
      [
        'Die Laufart lässt sich ändern, während noch geprüft wird',
        'isDisabled={starting || (check === null && problem === null)}',
        'isDisabled={starting}',
      ],
      [
        'Nach einer Ablehnung prüft „Neu prüfen“ wieder den echten Lauf',
        'onClick={() => checkAgain(mode)}',
        "onClick={() => checkAgain('normal')}",
      ],
      [
        'Der Probelauf heißt im Titel wie ein Start',
        '? [de.start.dryRunTitle, de.start.dryRunTitleOf]',
        '? [de.start.title, de.start.titleOf]',
      ],
    ],
  },
  {
    file: 'views/execute-view.tsx',
    tests: ['dry-run', 'execute-view'],
    faults: [
      [
        '„Probelauf“ öffnet den echten Start',
        "isDryRun={starting === 'dryRun'}",
        'isDryRun={false}',
      ],
      [
        '„Start“ öffnet den Probelauf',
        "onPress={() => setStarting('program')}",
        "onPress={() => setStarting('dryRun')}",
      ],
      [
        '„Probelauf“ geht, obwohl kein Start ginge',
        "disabled={!availability.start}\n            onPress={() => setStarting('dryRun')}",
        "disabled={!availability.connected}\n            onPress={() => setStarting('dryRun')}",
      ],
    ],
  },
  {
    file: 'api/protocol.ts',
    tests: ['protocol'],
    faults: [
      [
        'Eine unlesbare Sperre fällt nicht auf',
        'z_lock: (value) => value === null || isZLock(value),',
        'z_lock: () => true,',
      ],
      [
        'Eine unbekannte Laufart fällt nicht auf',
        '    (value.mode === null || isOneOf(value.mode, runModes)) &&\n',
        '',
      ],
    ],
  },
  {
    file: 'api/program-check.ts',
    tests: ['protocol'],
    faults: [
      [
        'Eine Startprüfung ohne Laufart gilt',
        '    !runModes.includes(value.mode as RunMode) ||\n',
        '',
      ],
      [
        'Ein halber erster Schnitt gilt',
        '    !(value.first_cut === null || isPlace(value.first_cut)) ||\n',
        '',
      ],
    ],
  },
];
