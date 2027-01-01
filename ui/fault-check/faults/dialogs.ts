import type { FaultyFile } from '../faults.ts';

/** Rückfragen und was sie verdecken. */
export const dialogFaults: readonly FaultyFile[] = [
  {
    file: 'components/dialog.tsx',
    tests: ['press-guard', 'connection', 'setup-view', 'start-dialog'],
    faults: [
      [
        'Ein Knopf der Seite behält unter dem Dialog den Fokus',
        'body.current?.focus();',
        'void 0;',
      ],
      [
        'Der Dialog nimmt „Stopp“ den Fokus weg',
        " && document.activeElement?.closest('.stop') == null",
        '',
      ],
      [
        'Neuer Inhalt nimmt dem alten Knopf den Fokus nicht',
        '  }, [content, isCovered]);',
        '  }, [isCovered]);',
      ],
      ['Esc schließt keinen Dialog', '      if (isEscape(event)) onCancel();\n', ''],
      [
        'Esc schließt zwei Dialoge auf einmal',
        'onCancel === undefined || isCovered',
        'onCancel === undefined',
      ],
      ['Unter einem Dialog bleibt der vorige bedienbar', '      inert={isCovered}\n', ''],
      ['Vorlesehilfen erkennen keinen Dialog', '      role="dialog"\n', ''],
      [
        'Nach dem Schließen liegt sofort die Seite unter dem Finger',
        'useCover<HTMLElement>(closesItself)',
        'useRef<HTMLElement>(null)',
      ],
      [
        'Der Dialog liegt in der gesperrten Seite statt darüber',
        'layer === null ? dialog : createPortal(dialog, layer)',
        'dialog',
      ],
    ],
  },
  {
    file: 'state/frame.ts',
    tests: ['connection'],
    faults: [
      [
        'Bedienen lässt sich der unterste Dialog statt des obersten',
        'frame?.dialogs.at(-1)',
        'frame?.dialogs.at(0)',
      ],
    ],
  },
  {
    file: 'components/confirm-dialog.tsx',
    tests: ['press-guard', 'setup-view'],
    faults: [
      [
        'Rückfrage lässt sich mit einem Doppeltipp bestätigen',
        'disabled={!canConfirm || !isSettled}',
        'disabled={!canConfirm}',
      ],
      [
        'Referenzfahrt beginnt, ohne dass jemand nachgesehen hat',
        'disabled={!canConfirm || !isSettled}',
        'disabled={!isSettled}',
      ],
    ],
  },
  {
    file: 'components/start-dialog.tsx',
    tests: ['start-dialog'],
    faults: [
      [
        'Wodurch sich der Nullpunkt geändert hat, steht nicht da',
        'cause: causeText(changed_by),',
        "cause: '',",
      ],
      [
        'Doppelklick startet das Programm',
        'check === null || !isSettled || ',
        'check === null || ',
      ],
      [
        'Startdialog: Nach neuer Prüfung zählt die alte Wartezeit',
        'useSettled(check?.check_id ?? null)',
        "useSettled('')",
      ],
      [
        'Start: Zahl der Wechsel fehlt',
        '        {check.tool_changes ? (',
        '        {check.tool_changes === -1 ? (',
      ],
      [
        'Start: Dauer verschweigt die Wechsel',
        '  return tool_changes ? interpolate(',
        '  return tool_changes === -1 ? interpolate(',
      ],
      [
        'Start: Esc schließt, während das Programm anläuft',
        'onCancel={starting ? undefined : onClose}',
        'onCancel={onClose}',
      ],
      ['Start: trotz offener Befunde', ' || check.findings.some(isOpen)', ''],
      [
        'Start: ein gesperrtes Programm läuft an',
        "finding.severity === 'block' || (finding.severity === 'confirm' && !confirmed.has(finding))",
        "finding.severity === 'confirm' && !confirmed.has(finding)",
      ],
      ['Start: Haken der vorigen Prüfung gelten weiter', '    setConfirmed(new Set());\n', ''],
      [
        'Start: der Service erfährt nicht, was bestätigt ist',
        '        confirmed: [...codes],\n',
        '        confirmed: [],\n',
      ],
      [
        'Start: Unterbrochen heißt nicht gestartet, sagt aber niemand',
        '      setProblem(de.start.unclear);\n',
        '',
      ],
      [
        'Startdialog lässt sich abbrechen, während der Start schon läuft',
        '<TouchButton disabled={starting} onClick={onClose}>',
        '<TouchButton onClick={onClose}>',
      ],
      [
        'Startdialog: Fahrbereich und Erlaubtes vertauscht',
        '              return range === undefined ? null : (\n',
        '              if (range !== undefined)\n                [range.min_mm, range.max_mm, range.travel_min_mm, range.travel_max_mm] = [\n                  range.travel_min_mm,\n                  range.travel_max_mm,\n                  range.min_mm,\n                  range.max_mm,\n                ];\n              return range === undefined ? null : (\n',
      ],
    ],
  },
  {
    file: 'components/tool-change-dialog.tsx',
    tests: ['tool-change-dialog', 'press-guard'],
    faults: [
      ['Wechsel: Bestätigung ohne Werkzeug', '{ event_id, tool }', '{ event_id }'],
      ['Wechsel: sofort zu bestätigen', 'disabled={!isReadable}', ''],
      [
        'Wechsel: drehende Spindel heißt „steht“',
        '          : spindle_at_rest\n',
        '          : true\n',
      ],
      [
        'Wechsel: unbekannt heißt „dreht noch“',
        '        {spindle_at_rest === null\n',
        '        {spindle_at_rest === undefined\n',
      ],
      [
        'Wechsel: T0 ist eingesetzt',
        '{tool === 0 ? de.toolChange.empty :',
        '{tool === -1 ? de.toolChange.empty :',
      ],
      [
        'Wechsel: ohne Art und Durchmesser',
        '          {details === null ? null : (',
        '          {details === null || tool > 0 ? null : (',
      ],
      ['Wechsel: zweimal bestätigt', '        {isConfirming ? (', '        {false ? ('],
      ['Wechsel: Abgelehnt, und es geht nie wieder', '    setConfirming(false);\n', ''],
      [
        'Wechsel: Abgelehnt, und niemand sagt warum',
        '      setProblem(response.message ?? commandReasonText(response.reason));\n',
        '',
      ],
      [
        'Wechsel: Verbindung weg, und niemand sagt es',
        '      setProblem(de.localErrors.connectionLost);\n',
        '',
      ],
      [
        'Wechsel: der alte Grund steht beim nächsten Versuch noch da',
        '{problem === null || isConfirming ? (',
        '{problem === null ? (',
      ],
      ['Wechsel: sagt nicht, dass alles gleich anläuft', '{de.toolChange.goesOn}', ''],
      [
        'Wechsel: sagt nicht, dass die vorige Bestätigung galt',
        '{previous === null ? null : (',
        '{previous !== undefined ? null : (',
      ],
      [
        'Wechsel: nennt den vorigen auch nach Minuten noch',
        ' < soonMs ? lastConfirmed.tool',
        ' < Infinity ? lastConfirmed.tool',
      ],
      [
        'Wechsel: derselbe Wechsel gilt als der nächste',
        'lastConfirmed === null || lastConfirmed.event_id === event_id',
        'lastConfirmed === null',
      ],
      [
        'Wechsel: eine abgelehnte Bestätigung heißt „bestätigt“',
        '      lastConfirmed = null;\n',
        '',
      ],
      [
        'Wechsel: der nächste ist schneller da als die Antwort',
        '    lastConfirmed = { event_id, tool, at: performance.now() };\n',
        '',
      ],
      [
        'Wechsel: nennt nach leerer Spindel T0',
        '          {previous === 0\n',
        '          {previous === -1\n',
      ],
      [
        'Wechsel: Unbekannt sieht aus wie Stillstand',
        "spindle_at_rest === true ? 'running' : 'danger'",
        "spindle_at_rest !== false ? 'running' : 'danger'",
      ],
      [
        'Wechsel: T0 soll eingesetzt werden',
        '          {tool === 0\n            ? de.toolChange.emptySpindle\n            : interpolate(de.toolChange.instruction, { tool })}',
        '          {interpolate(de.toolChange.instruction, { tool })}',
      ],
      [
        'Wechsel: niemand sagt, womit er sich abbrechen lässt',
        '        <p>{de.toolChange.abort}</p>\n',
        '',
      ],
      ['Wechsel: der Schutz danach ist zu kurz', ' closesItself title', ' title'],
      [
        'Werkzeugwechsel: groß steht die Tasche statt der Nummer',
        '{tool === 0 ? de.toolChange.noTool : `T${tool}`}</strong>',
        '{tool === 0 ? de.toolChange.noTool : `T${details?.pocket ?? tool}`}</strong>',
      ],
    ],
  },
  {
    file: 'features/setup/homing-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Referenzfahrt: beginnt, obwohl niemand nach dem Taster gesehen hat',
        '        pressed.every((name) => untouched.includes(name)) &&\n',
        '',
      ],
      [
        'Referenzfahrt: dass jemand nach dem Taster gesehen hat, erfährt der Service nicht',
        'target, untouched: pressed })',
        'target, untouched: [] })',
      ],
      [
        'Referenzfahrt: der Haken am Taster gilt weiter, obwohl er inzwischen frei war',
        '(name) => !canHome || !tripped.includes(name)',
        '() => !canHome',
      ],
      [
        'Referenzfahrt: der Haken am Taster gilt weiter, obwohl inzwischen jemand anderes fuhr',
        '(name) => !canHome || !tripped.includes(name)',
        '(name) => !tripped.includes(name)',
      ],
      [
        'Referenzfahrt: beginnt, obwohl niemand weiß, ob der Taster etwas berührt',
        '  else if (mayPush && probing === undefined) problem = de.homing.touchingUnknown;\n',
        '',
      ],
      [
        'Referenzfahrt: rät zu Z, obwohl es nach unten oder gar nicht fährt',
        "setup?.z.homing.direction === 'plus' ? 'up' : 'byHand'",
        "'up'",
      ],
      [
        'Referenzfahrt: fährt immer alle Achsen',
        'onConfirm({ atMark: byHand, onSwitch, target, untouched: pressed })}',
        "onConfirm({ atMark: byHand, onSwitch, target: 'all', untouched: pressed })}",
      ],
      ['Referenzfahrt: andere Achse gewählt, sofort zu bestätigen', '      content={target}\n', ''],
      ['Referenzfahrt: niemand warnt', '        {de.homing.warning}\n', ''],
      [
        'Referenzfahrt: Reihenfolge fehlt, und niemand sagt es',
        'else if (setup === undefined) problem = de.homing.unknown;',
        "else if (setup === undefined) problem = '';",
      ],
      [
        'Referenzfahrt: ein Haken gilt für alle Achsen',
        'onSwitch.every((axis) => checked.includes(axis))',
        '(onSwitch.length === 0 || checked.length > 0)',
      ],
      [
        'Referenzfahrt: beginnt, obwohl niemand die Schalter lesen kann',
        '  else if (io === undefined) problem = de.homing.switchesUnknown;\n',
        '',
      ],
      [
        'Referenzfahrt: ein Haken lässt sich nicht zurücknehmen',
        'before.filter((other) => other !== name)',
        'before',
      ],
      [
        'Referenzfahrt: ein Haken gilt weiter, obwohl niemand den Schalter lesen konnte',
        '    if (checked.length > 0) setChecked([]);\n',
        '',
      ],
      [
        'Referenzfahrt: ein Wackelkontakt am Schalter fällt nicht auf',
        '    if (lost.length > 0) setUnsteady([...unsteady, ...lost]);\n',
        '',
      ],
      [
        'Referenzfahrt: ein Wackelkontakt ist vergessen, sobald der Schalter wieder auslöst',
        'homingAxes(target).filter((axis) => unsteady.includes(axis))',
        'homingAxes(target).filter((axis) => unsteady.includes(axis) && !onSwitch.includes(axis))',
      ],
      [
        'Referenzfahrt: ein Haken gilt weiter, obwohl inzwischen jemand anderes fuhr',
        '      setSeen([]);\n      setChecked([]);\n',
        '      setSeen([]);\n',
      ],
      [
        'Referenzfahrt: fuhr jemand anderes, gelten seine Schalter als wackelig',
        '      setSeen([]);\n      setChecked([]);\n',
        '      setChecked([]);\n',
      ],
      [
        'Referenz von Hand: gilt, ohne dass jemand die Marke bestätigt',
        'byHand.every((axis) => placed.includes(axis))',
        'true',
      ],
      [
        'Referenz von Hand: die Marke gilt weiter, obwohl inzwischen jemand anderes fuhr',
        '    if (placed.length > 0) setPlaced([]);\n',
        '',
      ],
      [
        'Referenz von Hand: warnt vor einer Fahrt, die es nicht gibt',
        'byHand.length === homingAxes(target).length ? null',
        'byHand.length === 9 ? null',
      ],
      [
        'Referenzfahrt: lässt sich bestätigen, obwohl gerade keine möglich ist',
        '  if (!canHome) problem = de.homing.notNow;\n  else if (setup',
        '  if (setup',
      ],
      [
        'Referenzfahrt: ein Wackelkontakt ist vergessen, sobald kurz etwas anderes läuft',
        '      setSeen([]);\n      setChecked([]);\n',
        '      setSeen([]);\n      setChecked([]);\n      setUnsteady([]);\n',
      ],
    ],
  },
  {
    file: 'features/setup/homing-steps.ts',
    tests: ['setup-view'],
    faults: [
      [
        'Referenzfahrt: Z nach unten drückt den Taster in das Teil, und niemand fragt',
        "direction !== 'plus' || others.some(",
        'others.some(',
      ],
      [
        'Referenzfahrt: fährt X mit Z zusammen los, fragt niemand',
        'homing.sequence <= sequence)',
        'homing.sequence < sequence)',
      ],
      [
        'Referenzfahrt: nur X gewählt, und niemand fragt nach dem Taster',
        "  if (!moving.includes('z')) return others.length > 0;\n",
        "  if (!moving.includes('z')) return false;\n",
      ],
      [
        'Referenzfahrt: fragt nach einem Taster, der im Schrank liegt',
        "probing.touching === 'probe'",
        'probing.probe?.tripped === true',
      ],
      [
        'Referenzfahrt: auf den Messtaster achtet niemand',
        "...(probing.toolsetter?.tripped === true ? (['toolsetter'] as const) : []),",
        '',
      ],
      ['Referenzfahrt: Reihenfolge verkehrt herum', 'one - other', 'other - one'],
      [
        'Referenzfahrt: Z heißt „nach plus“ statt „nach oben“',
        "texts[axis === 'z' ? 'vertical' : 'flat'][direction]",
        'texts.flat[direction]',
      ],
      [
        'Referenzfahrt: nennt auch Achsen, die nicht fahren',
        "target === 'all' ? axes : [target]",
        'axes',
      ],
      [
        'Referenzfahrt: sagt nicht, dass die Achse zuerst andersherum fährt',
        'onSwitch.includes(axis) ? de.homing.awayFirst : de.homing.straight',
        'de.homing.straight',
      ],
      [
        'Referenzfahrt: nennt auch Schalter von Achsen, die nicht fahren',
        'homingAxes(target).filter((axis) => io.limits[axis].home === true)',
        'axes.filter((axis) => io.limits[axis].home === true)',
      ],
      [
        'Referenz von Hand: fragt auch nach Achsen, um die es nicht geht',
        "homingAxes(target).filter((axis) => setup[axis].homing.method === 'manual')",
        "axes.filter((axis) => setup[axis].homing.method === 'manual')",
      ],
    ],
  },
  {
    file: 'state/limits.ts',
    tests: ['setup-view', 'frame'],
    faults: [
      [
        'Vom Endschalter weg: bietet die Richtung auf ihn zu an',
        "min ? ['plus'] : ['minus']",
        "min ? ['minus'] : ['plus']",
      ],
      [
        'Vom Endschalter weg: rät die Richtung, wenn beide an einem Eingang hängen',
        "min && max ? ['minus', 'plus'] : ",
        '',
      ],
      [
        'Vom Endschalter weg: hält eine fehlende Leitung für ausgelöst',
        'if (min !== true && max !== true) return [];',
        'if (min === false && max === false) return [];',
      ],
    ],
  },
  {
    file: 'features/setup/leave-limit-dialog.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Vom Endschalter weg: lässt sich mitten in einer Fahrt noch einmal starten',
        '                    disabled={!canLeave}\n',
        '',
      ],
      [
        'Vom Endschalter weg: sagt „frei“, obwohl niemand die Schalter lesen kann',
        'io === undefined ? (',
        'io === null ? (',
      ],
      [
        'Vom Endschalter weg: sagt nicht, dass beide an einem Eingang hängen',
        'if (ways > 1) return isUncertain ? eitherOfSeveral : either;',
        '',
      ],
      [
        'Vom Endschalter weg: nennt eine Achse, die vielleicht gar nicht darauf steht',
        'const isUncertain = stuck.length > 1;',
        'const isUncertain = false;',
      ],
    ],
  },
];
