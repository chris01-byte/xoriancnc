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
        'Antasten lässt sich starten, ohne dass zu lesen ist, wo die Achsen stehen',
        '  if (status.position === undefined) return why.noPosition;\n',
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
      [
        'Skizze: Weiß niemand, wohin er fährt, zeigt sie nach rechts',
        "return y === undefined ? null : { axis: 'y', direction: y };",
        "return { axis: y === undefined ? 'x' : 'y', direction: y ?? 'plus' };",
      ],
      [
        'Skizze: Die Suche in Y zeigt beim Fahren in X',
        "return y === undefined ? null : { axis: 'y', direction: y };",
        "return y === undefined ? null : { axis: 'x', direction: y };",
      ],
      ['Skizze: Beim Messen fehlt die Schneide', 'return { tooth_direction: x };', 'return {};'],
      [
        'Wo ein breites Werkzeug am tiefsten ist, fragt niemand',
        'if (wide.lowestPoint === undefined) return { missing: why.chooseLowest };',
        "if (wide.lowestPoint === undefined) return { params: { tool, lowest_point: 'edge' } };",
      ],
      [
        'Ein breites Werkzeug lässt sich messen, ohne dass jemand die Schneide dreht',
        "wide.lowestPoint === 'edge' && !wide.isToothThere",
        "wide.lowestPoint === 'center' && !wide.isToothThere && wide.isToothThere",
      ],
      [
        'Ein breiter Bohrer wird an der Schneide gemessen',
        'lowest_point: wide.lowestPoint',
        "lowest_point: 'edge'",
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
        'Ob ein Werkzeug breiter ist als der Messtaster, merkt niemand',
        'tool.diameter_mm > setter.plate_diameter_mm',
        'tool.diameter_mm > 1000',
      ],
      [
        'Die Schneide soll immer nach rechts zeigen',
        'tooth: setter.tooth_direction',
        "tooth: 'plus' as const",
      ],
      [
        'Der Haken zur Schneide gilt auch für das nächste Werkzeug',
        'said.of === tool?.tool ? said',
        'said.of > 0 ? said',
      ],
      [
        'Der Haken zur Schneide lässt sich nicht zurücknehmen',
        'onWide({ isToothThere: !wide.isToothThere })',
        'onWide({ isToothThere: true })',
      ],
      [
        'Wer anders wählt, hat die Schneide schon bestätigt',
        'onWide({ isToothThere: false, lowestPoint })',
        'onWide({ isToothThere: true, lowestPoint })',
      ],
      [
        'Auf der Taste für die Mitte ist die Schneide gezeichnet',
        "center: { lowest_point: 'center' },",
        'center: { tooth_direction: wide.tooth },',
      ],
      [
        'Welches Werkzeug gemessen wird, steht nicht da',
        "kind === 'tool_length' ? de.probing.measuredTool : de.probing.knownLength",
        "'{length}'",
      ],
      [
        'Auf der Taste steht nicht, welches Werkzeug gemessen wird',
        '  if (tool === 0) return de.probing.startMeasuring;\n',
        '  if (tool >= 0) return de.probing.startMeasuring;\n',
      ],
      [
        'Als größter Suchweg steht immer 0 mm da',
        'probing?.probe?.max_search_distance_mm ?? 0',
        '0',
      ],
      [
        'Der Abstand von der Ecke heißt immer gleich',
        "de.probing.distance[form.sides.y_direction ?? 'unknown']",
        'de.probing.distance.plus',
      ],
      [
        'Zweimal gedrückt startet er zweimal',
        "'params' in order && !isUnderway &&",
        "'params' in order &&",
      ],
      ['Antasten startet ungelesen', ' && isSettled && isExpected;', ' && isExpected;'],
      [
        'Nennt jemand ein anderes Werkzeug, misst der nächste Druck schon dieses',
        ' && isSettled && isExpected;',
        ' && isSettled;',
      ],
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
        'Dass der Taster noch gegen etwas drückt, sagt niemand',
        'touches={status?.probing?.touching ?? null}',
        'touches={null}',
      ],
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
      [
        'Verfällt ein Ergebnis, liegt „Antasten starten“ unter dem Finger',
        'const shown = fresh ?? seen;',
        'const shown = fresh;',
      ],
      [
        'Ein Doppelklick wählt die Richtung gleich mit',
        '<fieldset className="step" disabled={!isSettled}>',
        '<fieldset className="step">',
      ],
      [
        'Beim Fahren zeigt die Skizze, was hier gewählt ist, und nicht, wohin es geht',
        'sidesWhile(running, probing?.directions ?? {})',
        'form.sides',
      ],
      [
        'Die Richtung von vorhin ist beim nächsten Ablauf vorgewählt',
        '                setKind(chosen);\n                setForm(emptyForm);\n',
        '                setKind(chosen);\n',
      ],
      [
        'Beim letzten Ergebnis steht nicht, in welcher Achse die Kante liegt',
        "kind === 'edge' && axis !== undefined",
        "kind === 'bore' && axis !== undefined",
      ],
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
        "  if (result.failure === '') {\n",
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
        'canTake={canApply && areNumbers',
        'canTake={areNumbers',
      ],
      [
        'Eine Zahl, die keine ist, lässt sich übernehmen',
        'canApply && areNumbers && wcs',
        'canApply && wcs',
      ],
      [
        'Ein verfallenes Ergebnis lässt sich noch übernehmen',
        '        {isGone ? (\n',
        '        {false ? (\n',
      ],
      [
        'Ist ein Ergebnis verfallen, sagt es niemand',
        '{isGone && problem === null ? (',
        '{false ? (',
      ],
      [
        'Während es übernommen wird, steht da, es gelte nicht mehr',
        'const isGone = isExpired && !isUnderway;',
        'const isGone = isExpired;',
      ],
      [
        'Verfällt es unter dem Finger, liegt dort sofort eine andere Taste',
        '<TouchButton disabled={!mayGoOn} onClick={onAgain}>',
        '<TouchButton onClick={onAgain}>',
      ],
      [
        'Nach „Stopp“ sagt niemand, dass der Taster noch am Teil anliegt',
        '{touches === null ? null : (',
        "{touches === null || result.kind !== 'surface' ? null : (",
      ],
      [
        'Beim Ergebnis stehen X und Y vertauscht da',
        '{spot[axis]}',
        '{spot[measured[measured.length - 1 - measured.indexOf(axis)] ?? axis]}',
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
    file: 'features/probing/sketch.tsx',
    tests: ['probing-dialog'],
    faults: [
      [
        'Skizze: Bei „vorn“ und „hinten“ zeigt der Pfeil in die falsche Richtung',
        "axis === 'x' ? [sign * x, y] : [y, sign * x]",
        "axis === 'x' ? [sign * x, y] : [y, -sign * x]",
      ],
      [
        'Skizze: Bei jeder Ecke sind links und rechts vertauscht',
        'return ([x, y]: Point): Point => [x_sign * x, y_sign * y];',
        'return ([x, y]: Point): Point => [-x_sign * x, y_sign * y];',
      ],
      [
        'Skizze: Die Schneide des breiten Werkzeugs zeigt zur anderen Seite',
        'const sign = signOf(tooth);',
        'const sign = -signOf(tooth);',
      ],
      [
        'Skizze: Statt der Oberfläche ist der Messtaster gezeichnet',
        '  surface: () => (\n    <>\n',
        '  surface: () => (\n    <>\n      <OnTheToolsetter />\n',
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
        '{limit === null ? null : <p>{limit}</p>}',
        '{null}',
      ],
      [
        'Beim Joggen sagt niemand, dass der Taster gegen etwas drückt',
        '  if (touches !== null) return <mark>{de.setup.touches[touches]}</mark>;\n',
        '',
      ],
      [
        'Warum es nur 120 mm/min sind, steht falsch da',
        '? untilTapped : untilKnown',
        '? withProbe : withProbe',
      ],
      [
        'Antippen, steht da, obwohl es noch gar nicht zählt',
        'status?.tool?.number === probe.tool ? untilTapped : untilKnown',
        'untilTapped',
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
        'Wer etwas berührt, steht unlesbar da, und niemand merkt es',
        '    (value.touching === null || isOneOf(value.touching, feelers)) &&\n',
        '',
      ],
      [
        'Ein Istwert gilt, obwohl niemand lesen kann, ob er stimmt',
        '    (value.z_doubt === null || isZDoubt(value.z_doubt)) &&\n',
        '',
      ],
      [
        'Eine Länge beim Nullen, die keine Zahl ist, steht am Istwert',
        '    isNumber(value.zeroed_length_mm) &&\n',
        '',
      ],
      [
        'Eine gemessene Stelle ohne Zahl gilt',
        'isOneOf(axis, axes) && isNumber(at)',
        'isOneOf(axis, axes)',
      ],
      [
        'Eine Richtung, die es nicht gibt, gilt',
        "isOneOf(axis, ['x', 'y']) && isOneOf(direction, ['plus', 'minus'])",
        "isOneOf(axis, ['x', 'y'])",
      ],
      [
        'Ein Taster, von dem niemand weiß, ob er geprüft ist, gilt',
        "isBooleanOrNull(value.tripped) && typeof value.proven === 'boolean'",
        'isBooleanOrNull(value.tripped)',
      ],
    ],
  },
];
