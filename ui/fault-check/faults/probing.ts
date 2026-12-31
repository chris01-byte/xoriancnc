import type { FaultyFile } from '../faults.ts';

/** Antasten und Werkzeuge messen (ADR-0031). */
export const probingFaults: readonly FaultyFile[] = [
  {
    file: 'features/probing/obstacle.ts',
    tests: ['probing-dialog'],
    faults: [
      [
        'Zum Messen eines Werkzeugs muss der Taster stecken',
        "kind === 'tool_length' || kind === 'calibrate_toolsetter' ? 'toolsetter' : 'probe'",
        "kind === 'calibrate_toolsetter' ? 'toolsetter' : 'probe'",
      ],
      [
        'Ohne Taster im Profil steht nicht da, warum es nicht geht',
        "return name === 'probe' ? why.noProbe : why.noToolsetter",
        'return why.noToolsetter',
      ],
      [
        'Antasten lässt sich starten, während etwas fährt',
        "  if (!isAllowed(status, 'probe.apply')) return why.notNow;\n",
        '',
      ],
      [
        'Antasten lässt sich starten, ohne zu wissen, was steckt',
        'tool === undefined || !tool.confirmed || tool.doubtful_numbers.length > 0',
        'tool === undefined || tool.doubtful_numbers.length > 0',
      ],
      [
        'Nach einem abgebrochenen Wechsel lässt sich Antasten starten',
        '|| !tool.confirmed || tool.doubtful_numbers.length > 0',
        '|| !tool.confirmed',
      ],
      [
        'Antasten lässt sich mit einem Fräser starten',
        '  if (number === probe) return null;\n',
        '  if (number !== 0) return null;\n',
      ],
      [
        'Der Taster lässt sich auf den Messtaster fahren',
        'return number === probe ? interpolate(why.isTheProbe, { tool: number }) : null;',
        'return null;',
      ],
      [
        'Mit leerer Spindel lässt sich eine Länge messen',
        '    if (number === 0) return why.needsTool;\n',
        '',
      ],
      [
        'Antasten lässt sich bei laufender Spindel starten',
        "  if (status.spindle.direction !== 'stopped') return why.spindleOn;\n",
        '',
      ],
      [
        'Antasten lässt sich starten, während die Spindel ausläuft',
        '  if (status.spindle.at_rest === false) return why.spindleTurning;\n',
        '',
      ],
      [
        'Ein Signal, das niemand kennt, gilt als frei',
        '  if (feeler.tripped === null) return why.unknown;\n',
        '',
      ],
      [
        'Mit ausgelöstem Taster lässt sich Antasten starten',
        '  if (feeler.tripped) return why.tripped[name];\n',
        '',
      ],
      [
        'Ein Messtaster ohne Höhe misst Längen',
        "  if (kind === 'tool_length' && probing.toolsetter?.reference == null) return why.notSetUp;\n",
        '',
      ],
      [
        'Ohne Bezugshöhe lässt sich die Länge des Tasters messen',
        "  if (kind === 'calibrate_length' && status.length_reference == null) return why.noHeight;\n",
        '',
      ],
    ],
  },
  {
    file: 'features/probing/order.ts',
    tests: ['probing-dialog'],
    faults: [
      [
        'Wohin er sucht, ist vorgewählt',
        "distance: '10', ring: '', sides: {}",
        "distance: '10', ring: '', sides: { axis: 'x', direction: 'plus' }",
      ],
      [
        'Der Abstand von der Ecke fehlt im Kommando',
        '{ params: { ...corner, distance_mm } }',
        '{ params: corner }',
      ],
      [
        'Ein Abstand von 0 mm lässt sich starten',
        'distance_mm >= 2 && distance_mm <= 100',
        'distance_mm >= 0 && distance_mm <= 100',
      ],
      [
        'Ein Ring von 1 m lässt sich starten',
        'diameter_mm >= 5 && diameter_mm <= 200',
        'diameter_mm >= 5',
      ],
      [
        'Das Kommando nennt nicht, welches Werkzeug gemessen wird',
        'return { params: { tool } };',
        'return { params: { tool: 1 + tool } };',
      ],
    ],
  },
  {
    file: 'features/probing/preparation.tsx',
    tests: ['probing-dialog'],
    faults: [
      [
        'Liegt das Teil links, sucht er nach rechts',
        "left: { axis: 'x', direction: 'minus' }",
        "left: { axis: 'x', direction: 'plus' }",
      ],
      [
        'Liegt das Teil vorn, sucht er nach hinten',
        "front: { axis: 'y', direction: 'minus' }",
        "front: { axis: 'y', direction: 'plus' }",
      ],
      [
        'An einer Innenecke sucht er wie an einer Außenecke',
        "kind === 'corner_outside' ? ['plus', 'minus'] : ['minus', 'plus']",
        "['plus', 'minus']",
      ],
      [
        'Vorn und hinten sind bei Ecken vertauscht',
        "y_direction: y === 'front' ? towardsLow : towardsHigh",
        "y_direction: y === 'back' ? towardsLow : towardsHigh",
      ],
      [
        'Ohne Fingertest lässt sich Antasten starten',
        'why === null && isProven &&',
        'why === null &&',
      ],
      [
        'Ein breites Werkzeug lässt sich messen, ohne dass jemand die Schneide dreht',
        '(!isWide || isToothThere) && ',
        '',
      ],
      [
        'Ob ein Werkzeug breiter ist als der Messtaster, merkt niemand',
        'tool.diameter_mm > (status?.probing?.toolsetter?.plate_diameter_mm ?? Infinity)',
        'tool.diameter_mm > 1000',
      ],
      [
        'Die Schneide soll immer nach rechts zeigen',
        "status?.probing?.toolsetter?.tooth_direction ?? 'plus'",
        "'plus'",
      ],
      [
        'Zweimal gedrückt startet er zweimal',
        '(!isWide || isToothThere) && !isUnderway;',
        '(!isWide || isToothThere);',
      ],
      ['Antasten startet ungelesen', 'disabled={!canStart || !isSettled}', 'disabled={!canStart}'],
      [
        'Niemand sagt, dass die Achsen inzwischen woanders stehen',
        "hasMoved: feeler === 'probe' && (x.hasMoved || y.hasMoved || z.hasMoved)",
        'hasMoved: false',
      ],
      [
        'Dass die Achsen gleich fahren, steht nicht da',
        'hasMoved ? de.probing.moved : de.probing.warning',
        "hasMoved ? de.probing.moved : ''",
      ],
      [
        'Wer den Taster antippt, sieht nicht, ob es ankommt',
        '? de.diagnostics.triggered\n            : de.diagnostics.free',
        '? de.diagnostics.free\n            : de.diagnostics.free',
      ],
    ],
  },
  {
    file: 'features/probing/probing-dialog.tsx',
    tests: ['probing-dialog'],
    faults: [
      [
        'Ein altes Ergebnis steht da wie ein neues',
        'useState(result?.result_id ?? null)',
        'useState<string | null>(null)',
      ],
      [
        'Ein Ergebnis aus der anderen Ansicht steht im falschen Dialog',
        'latest !== null && kinds.includes(latest.kind) ? latest : null',
        'latest',
      ],
      ['Ist ein Ergebnis verfallen, sagt es niemand', '    setProblem(de.probing.gone);\n', ''],
      [
        'Während er fährt, schließt Esc den Dialog',
        'onCancel={running === null ? onClose : undefined}',
        'onCancel={onClose}',
      ],
      [
        'Während er fährt, stehen noch Tasten da',
        '      {running !== null ? (\n',
        '      {running !== null && kind === null ? (\n',
      ],
      [
        'Warum er nicht beginnt, steht nicht da',
        '      setProblem(why);\n      setWaitsWith(null);\n',
        '      setWaitsWith(null);\n',
      ],
      [
        'Nach einer Absage bleibt die Taste grau',
        '      setProblem(why);\n      setWaitsWith(null);\n',
        '      setProblem(why);\n',
      ],
      [
        'Nach einem Fehlversuch ist die Wahl vergessen',
        '    setSetAside(latest?.result_id ?? null);\n    setSeen(null);\n',
        '    setSetAside(latest?.result_id ?? null);\n    setSeen(null);\n    setForm(emptyForm);\n',
      ],
    ],
  },
  {
    file: 'features/probing/outcome.tsx',
    tests: ['probing-dialog'],
    faults: [
      [
        'Ein gescheiterter Ablauf sieht aus wie ein Ergebnis',
        '  if (result.failure !== null) {\n',
        '  if (false) {\n',
      ],
      [
        'Das Übernehmen nennt nicht, welches System gemeint ist',
        '        wcs,\n        position_mm',
        '        position_mm',
      ],
      [
        'Die Zahl beim Übernehmen geht verloren',
        'position_mm: Object.fromEntries(wanted),',
        'position_mm: {},',
      ],
      [
        'Übernehmen lässt sich, während etwas fährt',
        'disabled={!canApply || !areNumbers',
        'disabled={!areNumbers',
      ],
      [
        'Eine Zahl, die keine ist, lässt sich übernehmen',
        '!canApply || !areNumbers || wcs',
        '!canApply || wcs',
      ],
      [
        'Ein Ergebnis lässt sich nach 0,7 s übernehmen',
        "${JSON.stringify(texts)}`, 'surpriseMs')",
        '${JSON.stringify(texts)}`)',
      ],
      [
        'Nach dem Übernehmen zeigt niemand, wo die Achsen am Werkstück stehen',
        '      onZero?.();\n',
        '',
      ],
      [
        'Ist das Übernehmen abgelehnt, geht der Dialog trotzdem zu',
        "      if (response.status === 'rejected') return rejectionText(response);\n",
        '',
      ],
      [
        'Der Durchmesser der Kugel landet in der Länge',
        "[isLength ? 'length_mm' : 'diameter_mm']: value",
        "['length_mm']: value",
      ],
      [
        'Der Unterschied zur Tabelle hat das falsche Vorzeichen',
        '{value - before}',
        '{before - value}',
      ],
      [
        'Liegt der Messtaster tiefer, steht da höher',
        'shift_mm > 0 ? higher : lower',
        'shift_mm < 0 ? higher : lower',
      ],
      [
        'Bei einer Bohrung steht ein falscher Durchmesser da',
        '<Fact label={de.probing.diameter}>{result.diameter_mm}</Fact>',
        '<Fact label={de.probing.diameter}>{0}</Fact>',
      ],
    ],
  },
  {
    file: 'features/setup/jog-choices.ts',
    tests: ['setup-view'],
    faults: [
      [
        'Mit dem Taster steht eine Geschwindigkeit da, die nicht gefahren wird',
        'Math.min((maximum * speed) / 100, limit ?? Infinity)',
        '(maximum * speed) / 100',
      ],
    ],
  },
  {
    file: 'views/setup-view.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Dass der Taster das Joggen bremst, steht nicht da',
        '{interpolate(de.setup.withProbe, { limit: formatWhole(limit) })}',
        "{''}",
      ],
    ],
  },
  {
    file: 'views/tools-view.tsx',
    tests: ['tools-view'],
    faults: [
      [
        'Beim Eintragen einer Länge verschwinden alle anderen Werkzeuge',
        'replace([...othersThan(entry, dialog), entry], dialog.table)',
        'replace([entry], dialog.table)',
      ],
      [
        'Ohne Messtaster bietet die Ansicht an, Längen zu messen',
        "...(toolsetter === null ? [] : (['tool_length', 'calibrate_toolsetter'] as const)),",
        "...(['tool_length', 'calibrate_toolsetter'] as const),",
      ],
      [
        'Ohne Taster bietet die Ansicht an, ihn zu messen',
        "...(probe === null ? [] : (['calibrate_length', 'calibrate_tip'] as const)),",
        "...(['calibrate_length', 'calibrate_tip'] as const),",
      ],
      [
        'Gemessen wird, solange noch offen ist, welche Maße gelten',
        "onPress={() => change('measure')}",
        "onPress={() => show('measure')}",
      ],
    ],
  },
  {
    file: 'views/diagnostics-view.tsx',
    tests: ['diagnostics-view'],
    faults: [
      [
        'Ein Taster, den niemand angetippt hat, heißt einfach „frei“',
        'return proven ? state : interpolate(de.diagnostics.unproven, { state });',
        'return state;',
      ],
      [
        'Ein Signal, das niemand kennt, heißt in der Diagnose „frei“',
        '  if (tripped === null) return de.common.unknown;\n',
        '',
      ],
    ],
  },
  {
    file: 'api/protocol.ts',
    tests: ['protocol'],
    faults: [
      [
        'Eine gemessene Stelle ohne Zahl gilt',
        'isOneOf(axis, axes) && isNumber(at)',
        'isOneOf(axis, axes)',
      ],
      [
        'Ein Taster, von dem niemand weiß, ob er geprüft ist, gilt',
        "isBooleanOrNull(value.tripped) && typeof value.proven === 'boolean'",
        'isBooleanOrNull(value.tripped)',
      ],
    ],
  },
];
