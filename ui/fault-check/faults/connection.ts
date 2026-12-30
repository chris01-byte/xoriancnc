import type { FaultyFile } from '../faults.ts';

/** Verbindung, Status und Vertrag. */
export const connectionFaults: readonly FaultyFile[] = [
  {
    file: 'state/websocket-client.ts',
    tests: ['websocket-client'],
    faults: [
      [
        'Ein zu langes Geheimnis endet in einer Schleife ohne „Stopp“',
        'const secret = whole.slice(0, longestSecret);',
        'const secret = whole;',
      ],
      [
        'Die Oberfläche fragt nur einmal nach der Zeit',
        'isOnline && steady - this.clockAskedAt >= clockIntervalMs',
        'isOnline && steady < 0',
      ],
      [
        'Die Oberfläche fragt ständig nach der Zeit',
        'isOnline && steady - this.clockAskedAt >= clockIntervalMs',
        'isOnline',
      ],
      [
        'Die Antwort auf die Frage nach der Zeit bleibt ungenutzt',
        '      if (askedAt !== undefined) this.age.synchronise(askedAt, message.now);\n',
        '      void askedAt;\n',
      ],
      [
        'Die Antwort zählt ab ihrer Ankunft',
        'this.age.synchronise(askedAt, message.now)',
        'this.age.synchronise(now(), message.now)',
      ],
      [
        'Antworten auf die Uhr zählen als Lebenszeichen',
        '      // Zählt nicht als Lebenszeichen: Ohne neue Werte nützt eine Verbindung nichts.\n',
        '      this.heardAt = now();\n',
      ],
      [
        'Nach einem Abriss gilt der alte Abstand der Uhren',
        '        this.age = new StatusAge(this.askedAt);\n',
        '',
      ],
      [
        'Verbindungsaufbau zählt nicht zum Alter',
        '        this.age = new StatusAge(this.askedAt);\n',
        '        this.age = new StatusAge(now());\n',
      ],
      [
        'Standby fällt nicht auf',
        '    if (sleptMs > asleepMs) {\n',
        '    if (sleptMs > Number.MAX_VALUE) {\n',
      ],
      [
        'Nach dem Standby stehen alte Werte da',
        '      this.startedAt = Number.NEGATIVE_INFINITY;\n',
        '',
      ],
      [
        'Gestellte Uhr gilt als Standby',
        '    if (sleptMs > asleepMs) {\n',
        '    if (Math.abs(sleptMs) > asleepMs) {\n',
      ],
      ['Überlastete Seite sagt nie, dass ihre Werte alt sind', ' && !this.skippedCheck) {', ') {'],
      [
        'Nach einem Hänger der Seite blitzt die Tafel auf',
        'lateMs > pageStoodStillMs && !this.skippedCheck',
        'lateMs < 0',
      ],
      [
        'Stopp ohne Verbindung fällt weg',
        "    if (action === 'program.stop' || action === 'machine.disable') {\n      return this.stop(action);\n    }\n",
        '',
      ],
      [
        'Kommandos vor alten Werten gehen hinaus',
        "(connection !== 'online' || freshness === 'lost')",
        "(connection !== 'online')",
      ],
      [
        'Kommandos ohne Verbindung gehen hinaus',
        "(connection !== 'online' || freshness === 'lost')",
        "(freshness === 'lost')",
      ],
      ['Loslassen des Jogs wird gesperrt', "  'jog.stop',\n", ''],
      ['Abbruch des Antastens wird gesperrt', "  'probe.abort',\n", ''],
      [
        'Kommandos sagen nicht, vor welchen Werten sie gegeben wurden',
        '      request.seen_at = this.seenAt;\n',
        '',
      ],
      [
        'Stumme Verbindung bleibt',
        '    return !expectsNothing && silentMs >= silenceMs;\n',
        '    return !expectsNothing && silentMs < 0;\n',
      ],
      [
        'Vor der Anmeldung bricht die Verbindung ab',
        '    return !expectsNothing && silentMs >= silenceMs;\n',
        '    return silentMs >= silenceMs;\n',
      ],
      [
        'Verbindungsversuch ohne Ende',
        '      return silentMs >= openingMs;\n',
        '      return silentMs < 0;\n',
      ],
      [
        'Alte Verbindung liefert weiter',
        '      if (this.socket === socket) this.handleMessage(event.data);\n',
        '      this.handleMessage(event.data);\n',
      ],
      [
        'Unverständliche Nachricht bleibt ohne Folge',
        '    if (message === null) {\n      this.giveUp(this.socket);\n',
        '    if (message === null) {\n',
      ],
      ['Offene Kommandos warten nach dem Abbruch für immer', '    rejectAll(this.pending);\n', ''],
      ['Nach dem Verbinden fehlt der Stopp', '        this.stops.connected();\n', ''],
      ['Nachholen bei jedem Status', '      if (connects) {\n', '      if (true) {\n'],
      [
        'Anmeldung zählt als Warten auf Werte',
        '      this.startedAt = now();\n    }\n    const',
        '    }\n    const',
      ],
      [
        'Kein neuer Verbindungsversuch',
        '        this.openSocket();\n      }, this',
        '      }, this',
      ],
      ['Bestätigung des Empfangs kommt nicht an', '      this.stops.received(message.id);\n', ''],
      ['Wiederholter Stopp ist nicht zu erkennen', '      request.resent = true;\n', ''],
      ['Alte Verbindung bleibt offen', '    socket?.close();\n', ''],
      [
        'Zugang nach dem Abriss bleibt gültig',
        '    this.accessTokenValue = null;\n    this.store.markInterrupted();\n',
        '    this.store.markInterrupted();\n',
      ],
      [
        'Fremde Ablehnung erscheint als eigene',
        "message.status === 'rejected' && this.pending.has(message.id)",
        "message.status === 'rejected'",
      ],
      [
        'Offene Anmeldung wartet nach dem Abriss für immer',
        '    rejectAll(this.pendingAccess);\n',
        '',
      ],
      [
        'Überlastete Seite prüft nach dem ersten Hänger nie wieder nach',
        '    this.skippedCheck = false;\n',
        '',
      ],
      [
        'Vor der Anmeldung gehen Kommandos hinaus',
        "    if (this.store.getSnapshot().connection === 'login') {\n      // Der Service",
        "    if (this.store.getSnapshot().connection === 'connecting') {\n      // Der Service",
      ],
      [
        'Kennungen auf jedem Gerät gleich',
        '  const bytes = crypto.getRandomValues(new Uint8Array(16));\n',
        '  const bytes = new Uint8Array(16);\n',
      ],
      [
        'Nach der Anmeldung zählt das Alter von vorher',
        '    this.age = new StatusAge(0);\n    const lockedUntil',
        '    const lockedUntil',
      ],
      [
        'Nach langem Warten trennt die Anmeldung sofort',
        '    this.heardAt = this.askedAt = now();\n    this.memory.offer',
        '    this.askedAt = now();\n    this.memory.offer',
      ],
      [
        'Nach der Anmeldung gelten die Werte als uralt',
        '    this.heardAt = this.askedAt = now();\n    this.memory.offer',
        '    this.heardAt = now();\n    this.memory.offer',
      ],
      [
        'Nach einer Unterbrechung meldet sich niemand von selbst an',
        '      this.logInFromMemory();\n    };',
        '    };',
      ],
      [
        'Die Seite fragt, obwohl die Anmeldung schon unterwegs ist',
        '      if (this.pendingAccess.size === 0) this.demandLogin(null);\n',
        '      this.demandLogin(null);\n',
      ],
      [
        'Ein falsches Geheimnis geht bei jedem Verbinden wieder hinaus',
        '      this.memory.forget(secret);\n',
        '',
      ],
      [
        'Gilt der alte Schlüssel nicht mehr, versucht es niemand mit dem neuen',
        'if (!isLocked && this.memory.read() !== null) {',
        "if (!isLocked && secret === '') {",
      ],
      [
        'Nach einer Sperre meldet sich ein Gerät nie wieder von selbst an',
        '    if (isLocked) this.waitForUnlocking(response.locked_seconds ?? 0);\n',
        '',
      ],
      [
        'Nach einer Sperre meldet sich ein Gerät zweimal an, und der Service trennt',
        'if (isWaiting && this.pendingAccess.size === 0) this.logInFromMemory();',
        'if (isWaiting || this.pendingAccess.size === 0) this.logInFromMemory();',
      ],
      [
        'Eine Anmeldung ohne Antwort wartet für immer',
        "connection === 'login' && this.pendingAccess.size === 0;",
        "connection === 'login';",
      ],
      [
        'Eine aufgegebene Verbindung meldet sich noch an',
        '      if (this.socket !== socket) return;\n      this.heardAt',
        '      this.heardAt',
      ],
      [
        'Im Netz unverschlüsselt: Die Seite verbindet sich nie',
        "isNetworkPage() ? 'wss:' : 'ws:'",
        "'ws:'",
      ],
      [
        'Eine Sperre löscht das richtige Kennwort',
        "if (response.reason === 'invalid_secret' && secret !== undefined) {",
        'if (secret !== undefined) {',
      ],
      [
        'Was gilt, ersetzt der nächste Link',
        '      if (secret !== undefined) this.memory.keep(secret);\n',
        '',
      ],
      ['Eine abgelehnte Anmeldung bleibt stumm', '    this.demandLogin(response);\n', ''],
      [
        'Ein nachgereichter Schlüssel meldet zweimal an',
        "if (this.store.getSnapshot().connection === 'login') this.logInFromMemory();",
        'this.logInFromMemory();',
      ],
      [
        'Im Netz fragt die Seite nach dem Schlüssel',
        '      this.accessMethod = message.method;\n',
        '',
      ],
    ],
  },
  {
    file: 'state/machine-store.ts',
    tests: ['machine-store', 'control-failure'],
    faults: [
      [
        'Unlesbares Feld behält seinen alten Wert',
        "      if (name !== 'access' && unreadable.includes(name)) delete status[name];\n",
        '      void name;\n',
      ],
      ['Fehlende Nachricht fällt nicht auf', ' && seq === lastSeq + 1) {', ') {'],
      [
        'Nachgelieferte Meldungen stehen doppelt da',
        '    if (messages.some((known) => known.event.event_id === event.event_id)) {\n      return;\n    }\n',
        '',
      ],
      [
        'Lücke in den Meldungen bleibt unerwähnt',
        'event.number > (event.number > latest ? latest : 0) + 1',
        'event.number > (event.number > latest ? latest : 0) + 1000',
      ],
      [
        'Fehlende älteste Meldungen bleiben unerwähnt',
        'messages[0]?.event.number ?? 0',
        'messages[0]?.event.number ?? event.number - 1',
      ],
      ['Meldungen wachsen ohne Grenze', '.slice(0, keptMessages)', ''],
      [
        'Vor der Anmeldung stehen alte Werte da',
        "connection: 'login', login, status: null, messages: []",
        "connection: 'login', login, messages: []",
      ],
      [
        'Vor der Anmeldung stehen alte Meldungen da',
        "connection: 'login', login, status: null, messages: []",
        "connection: 'login', login, status: null",
      ],
      [
        'Abbruch der Verbindung bleibt unerwähnt',
        "    this.setState({ connection: 'interrupted', lastSeq: null });\n  }",
        '    this.setState({ lastSeq: null });\n  }',
      ],
      ['Nach einer Unterbrechung warnt die Anmeldung vor nichts', '      wasLoggedIn: true,\n', ''],
      [
        'Schon beim ersten Öffnen warnt die Anmeldung vor einer fahrenden Maschine',
        '  wasLoggedIn: false,\n',
        '  wasLoggedIn: true,\n',
      ],
      [
        'Lücke im Status lässt den alten stehen',
        "connection: 'interrupted', status: null, lastSeq: null });\n      return 'reconnect'",
        "connection: 'interrupted', lastSeq: null });\n      return 'reconnect'",
      ],
      [
        'Abgelehnter Stopp steht nach dem Neustart weiter da',
        "recovered && stopNotice?.state === 'refused' ? null : stopNotice",
        'stopNotice',
      ],
      [
        'Überholter Fehler bleibt nach dem Neustart stehen',
        'commandError: isOutdated ? null : commandError,',
        'commandError,',
      ],
      [
        'Profil: der Service hat es nachgeholt, und oben steht noch „ist offen“',
        'activationError: isMadeUpFor(this.open, this.activation) ? null : activationError,',
        'activationError,',
      ],
      [
        'Profil: solange es startet, steht oben noch die alte Absage',
        "(now.state === 'starting' || now.state === 'ready')",
        "now.state === 'ready'",
      ],
      [
        'Profil: auch wenn es gescheitert ist, verschwindet „ist offen“',
        "    (now.state === 'starting' || now.state === 'ready') &&\n",
        '',
      ],
      [
        'Profil: nach dem Abmelden steht die Absage noch da',
        '    this.clearRejections();\n  }\n\n  public showAge(',
        '    this.setState({ commandError: null });\n  }\n\n  public showAge(',
      ],
      [
        'Profil: ein altes „aktiv“ gilt als Antwort auf einen neuen Auftrag',
        '    activationText(now) !== open.before\n',
        '    true\n',
      ],
      [
        'Profil: gilt ein anderes, verschwindet „ist offen“',
        '    now?.name === open.profile &&\n',
        '    now !== null &&\n',
      ],
      [
        'Profil: „ist offen“ steht da, obwohl es schon gilt',
        '    if (isMadeUpFor(this.open, this.activation)) return; // Nur die Antwort fehlte.\n',
        '',
      ],
      [
        'Profil: ist die Aktivierung kurz nicht lesbar, gilt die alte danach als neu',
        'status.profile_activation ?? this.activation',
        'status.profile_activation ?? null',
      ],
      [
        'Profil: wer nach einer Absage den Entwurf speichert, sieht sie nicht mehr',
        "this.setState({ activationError: this.failureNow('activation', message) });",
        "this.setState({ commandError: this.failureNow('activation', message) });",
      ],
      [
        'Ein Fehlschlag bleibt stehen, auch wenn der nächste Versuch gelingt',
        '    if (this.state.commandError?.about !== undefined) this.setState({ commandError: null });\n',
        '',
      ],
      [
        'Ein neuer Versuch räumt auch ein abgelehntes Kommando weg',
        'if (this.state.commandError?.about !== undefined) this.setState',
        'this.setState',
      ],
      [
        'Profil: aktiviert ein anderes Fenster eines dieses Namens, verschwindet die Absage',
        'this.open = open === undefined ? undefined : { profile: open, before };',
        "this.open = { profile: open ?? 'neu', before };",
      ],
      [
        'Profil: ist der nächste Auftrag angenommen, steht oben noch die alte Absage',
        '  public acceptActivation(): void {\n    this.setState({ activationError: null });\n',
        '  public acceptActivation(): void {\n',
      ],
      [
        'Profil: ist die Absage gelesen, steht sie weiter oben',
        'this.setState({ activationError: null, commandError: null });',
        'this.setState({ commandError: null });',
      ],
      [
        'Eine Ablehnung weiß nicht, nach welcher Meldung sie kam',
        'const after = this.state.messages[0]?.event.event_id ?? null;',
        'const after = null;',
      ],
      [
        'Eine Ablehnung weiß nicht, wann sie kam',
        'at: new Date().toISOString()',
        'at: new Date(0).toISOString()',
      ],
    ],
  },
  {
    file: 'state/status-age.ts',
    tests: ['status-age'],
    faults: [
      [
        'Alter zählt erst ab der Ankunft',
        '    return Math.min(this.latest.receivedAt, this.latest.sentAt - Math.min(...this.leads));\n',
        '    return this.latest.receivedAt;\n',
      ],
      [
        'Die schlechteste Messung der Uhr zählt',
        'Math.min(...this.leads)',
        'Math.max(...this.leads)',
      ],
      [
        'Nur die letzte Messung der Uhr zählt',
        'Math.min(...this.leads)',
        '(this.leads.at(-1) ?? 0)',
      ],
      [
        'Alte Messungen der Uhr zählen für immer',
        '    if (this.leads.length > clockSamples) this.leads.shift();\n',
        '',
      ],
      [
        'Ohne Zeit des Service gilt jeder Status als neu',
        'if (this.leads.length === 0) return this.openedAt;',
        'if (this.leads.length === 0) return this.latest.receivedAt;',
      ],
      [
        'Nach einem Standby kommen Werte aus der Zukunft',
        'Math.min(this.latest.receivedAt, this.latest.sentAt - Math.min(...this.leads))',
        'this.latest.sentAt - Math.min(...this.leads)',
      ],
      ['Grau erst nach 5 s', 'staleAfterMs = 500', 'staleAfterMs = 5000'],
      ['Tafel erst nach 3 s', 'lostAfterMs = 2000', 'lostAfterMs = 3000'],
      ['Zwanzig Messungen der Uhr werden zu zweien', 'clockSamples = 20', 'clockSamples = 2'],
    ],
  },
  {
    file: 'state/action-availability.ts',
    tests: ['action-availability', 'unavailable-functions', 'connection'],
    faults: [
      [
        'Zu alte Werte bleiben zu sehen',
        "  return freshness === 'lost' || connection === 'login' ? null : status;\n",
        "  return connection === 'login' || freshness === undefined ? null : status;\n",
      ],
      [
        'Unbekannte Tätigkeit erlaubt alles',
        '    activity !== undefined &&\n    rule.during.includes(activity) &&\n',
        '    (activity === undefined || rule.during.includes(activity)) &&\n',
      ],
      [
        'Unlesbare Referenz gilt als referenziert',
        '(homed !== undefined && homed.x && homed.y && homed.z)',
        '(homed === undefined || (homed.x && homed.y && homed.z))',
      ],
      [
        'Unlesbare Sperrliste gibt alles frei',
        '?.includes(name) ?? true',
        '?.includes(name) ?? false',
      ],
      ['Stopp geht nur mit Verbindung', '    stop: true,\n', '    stop: status !== null,\n'],
      [
        'Ausschalten geht nur mit Verbindung',
        '    disable: true,\n',
        '    disable: status !== null,\n',
      ],
      [
        'Bewegen geht ohne Verbindung',
        "  return state.connection === 'online' ? visibleStatus(state) : null;\n",
        '  return visibleStatus(state);\n',
      ],
      [
        'Nullpunkt lässt sich setzen, ohne dass jemand weiß, in welchem Koordinatensystem',
        ' && status?.active_wcs !== undefined',
        '',
      ],
      [
        '„Maschine einschalten“ sieht drückbar aus, obwohl sie an ist',
        " && status?.machine_state !== 'on'",
        '',
      ],
      [
        'Im Not-Aus lässt sich nicht einschalten',
        "status?.machine_state !== 'on'",
        "status?.machine_state === 'off'",
      ],
    ],
  },
  {
    file: 'api/protocol.ts',
    tests: ['protocol', 'tools-view'],
    faults: [
      [
        'Eine Länge, die keine Zahl ist, landet in der Tabelle',
        'isRecord(value) && isNumber(value.length_mm) && isLengthReference(value.reference)',
        'isRecord(value) && isLengthReference(value.reference)',
      ],
      ['Eine Tabelle ohne Stand gilt als eine', "    typeof value.checksum === 'string' &&\n", ''],
      [
        'Unverständliches Feld fällt nicht auf',
        '      ...known.filter((name) => !(name in patch)),\n',
        '',
      ],
      [
        'Voller Status ohne Rolle gilt',
        '  if (full && patch.access === undefined) {\n    return null;\n  }\n',
        '',
      ],
      [
        'Offene Bestätigung ungeprüft',
        'Array.isArray(value) && value.every(isPendingToolChange)',
        'Array.isArray(value)',
      ],
      [
        'Vertrag: Zustand der Spindel fehlt unbemerkt',
        "    (value.spindle_at_rest === null || typeof value.spindle_at_rest === 'boolean') &&\n",
        '',
      ],
      [
        'Ein unbekannter Zustand des Netzes kostet alle Werte',
        "return isRecord(value) && isOneOf(value.role, ['observer', 'operator']);",
        "return isRecord(value) && isOneOf(value.role, ['observer', 'operator']) && readNetwork(value as never) !== null;",
      ],
      [
        'Ein unbekannter Zustand des Netzes gilt als verstanden',
        "    isOneOf(network.state, ['closed', 'open', 'failed']) &&\n",
        '',
      ],
    ],
  },
  {
    file: 'api/program-check.ts',
    tests: ['protocol'],
    faults: [
      [
        'Vertrag: Zahl der Wechsel unlesbar',
        '    !(value.tool_changes === null || isCount(value.tool_changes)) ||\n',
        '',
      ],
      [
        'Vertrag: halbe Wechsel',
        'isCount(value.tool_changes)',
        "typeof value.tool_changes === 'number'",
      ],
    ],
  },
  {
    file: 'components/connection-lost.tsx',
    tests: ['connection'],
    faults: [],
  },
  {
    file: 'components/unreadable-notice.tsx',
    tests: ['connection'],
    faults: [
      [
        'Unlesbares bleibt unerwähnt',
        '  if (missing.length === 0) {',
        '  if (missing.length >= 0) {',
      ],
      [
        'Unbekannte Tätigkeit klingt harmlos',
        "const blind = missing.includes('activity') || missing.includes('link');",
        'const blind = missing.length > 99;',
      ],
      [
        'Alles unlesbar klingt nach einzelnen Feldern',
        'missing.length === statusFieldNames.length - 1',
        'missing.length === statusFieldNames.length',
      ],
    ],
  },
  {
    file: 'components/access-dialog.tsx',
    tests: ['access-dialog', 'connection', 'safety-styles'],
    faults: [
      [
        'Am Schlüssel aus dem Terminal klebt die nächste Zeile',
        "const key = isPassword ? null : keyIn(event.clipboardData.getData('text'));",
        'const key = null as string | null;',
      ],
      [
        'Aus einem Kennwort mit „#key=“ wird ein anderes',
        "const key = isPassword ? null : keyIn(event.clipboardData.getData('text'));",
        "const key = keyIn(event.clipboardData.getData('text'));",
      ],
      [
        'Hinter der Anmeldung liegt nichts geschützt',
        '  const surface = useCover<HTMLFormElement>();\n',
        '  const [surface] = useState(() => ({ current: null as HTMLFormElement | null }));\n',
      ],
      [
        'Nach dem Funkloch nennt die Anmeldung den Not-Aus nicht',
        '{wasLoggedIn && notice === null ? (',
        '{wasLoggedIn && notice !== null ? (',
      ],
      [
        'Die Anmeldung geht zweimal hinaus',
        "if (secret === '' || isPending || isLocked) return;",
        "if (secret === '' || isLocked) return;",
      ],
      [
        'Während einer Sperre geht die Anmeldung trotzdem hinaus',
        "if (secret === '' || isPending || isLocked) return;",
        "if (secret === '' || isPending) return;",
      ],
      [
        'Ein mitkopiertes Leerzeichen macht den Schlüssel ungültig',
        '?? typed.trim();',
        '?? typed;',
      ],
      [
        'Die ganze Adresse aus dem Terminal gilt als falscher Schlüssel',
        "(method === 'access_key' ? keyIn(typed) : null)",
        '(method === null ? keyIn(typed) : null)',
      ],
      [
        'Ein Kennwort, das wie eine Adresse aussieht, geht verstümmelt hinaus',
        "(method === 'access_key' ? keyIn(typed) : null)",
        '(method !== null ? keyIn(typed) : null)',
      ],
      [
        'Das Geheimnis bleibt nach der Anmeldung im Feld stehen',
        ".then(() => onType(''))",
        '.then(() => undefined)',
      ],
      [
        'Keine Antwort auf die Anmeldung, und niemand erfährt es',
        '.catch(() => setHasFailed(true))',
        '.catch(() => undefined)',
      ],
      [
        'Ein Gerät ohne Kennwort verspricht, sich von selbst wieder anzumelden',
        '{isLocked && login.retries ? <p>',
        '{isLocked ? <p>',
      ],
      [
        'Der Browser will den Schlüssel speichern und legt seine Blase auf „Stopp“',
        "type={isPassword ? 'password' : 'text'}",
        'type="password"',
      ],
      [
        'Warum die Anmeldung scheiterte, sagt niemand',
        "login.refusal?.reason === 'invalid_secret' ? texts.refused : null",
        "login.refusal?.reason === '' ? texts.refused : null",
      ],
      [
        'Eine Sperre klingt wie ein falsches Kennwort',
        "login.refusal?.reason === 'invalid_secret' ? texts.refused : null",
        'login.refusal === null ? null : texts.refused',
      ],
      ['Dass der Zugang gesperrt ist, sagt niemand', '[refusedText, lockedText]', '[refusedText]'],
      [
        'Anmeldung lässt den Fokus auf der Seite',
        '  useEffect(() => surface.current?.focus(), [surface]);\n',
        '',
      ],
      [
        'Eingabetaste meldet nicht an',
        '      onSubmit={submit}\n',
        '      onSubmit={(event) => event.preventDefault()}\n',
      ],
    ],
  },
  {
    file: 'components/control-banner.tsx',
    tests: ['control-failure'],
    faults: [
      [
        'Steuerung ausgefallen: die Ursache fehlt',
        '      {failure === null ? null : <p className="banner__cause">{failure.cause}</p>}\n',
        '',
      ],
      [
        'Steuerung ausgefallen: Beobachter bekommen „Neu starten“',
        '      {readOnly ? null : (\n',
        '      {readOnly === undefined ? null : (\n',
      ],
      [
        'Steuerung ausgefallen: Neustart geht mehrmals hinaus',
        'disabled={requested}',
        'disabled={false}',
      ],
      [
        'Balken verschwindet von selbst, und niemand ist geschützt',
        '  const surface = useCover<HTMLElement>(true);\n',
        '  const [surface] = useState(() => ({ current: null as HTMLElement | null }));\n',
      ],
      [
        'Balken verschwindet, und der Schutz endet zu früh',
        'useCover<HTMLElement>(true)',
        'useCover<HTMLElement>()',
      ],
    ],
  },
  {
    file: 'state/use-clock.ts',
    tests: ['connection', 'access-dialog'],
    faults: [
      [
        'Tafel und Sperre zählen nicht mit',
        'const timer = setInterval(() => setNow(performance.now()), 1000);',
        'const timer = setInterval(() => undefined, 1000);',
      ],
    ],
  },
  {
    file: 'state/secret-memory.ts',
    tests: ['secret-memory', 'connection'],
    faults: [
      [
        'Der Schlüssel bleibt in der Adresszeile stehen',
        "      window.history.replaceState(null, '', window.location.pathname + window.location.search);\n",
        '',
      ],
      ['Der Schlüssel aus der Adresse kommt nicht an', "      if (key !== '') offer(key);\n", ''],
      [
        'Ein alter Link im selben Tab ersetzt den Schlüssel, der gilt',
        '    if (secret !== accepted.value) offered.write(secret);\n',
        '    accepted.write(secret);\n',
      ],
      [
        'Während einer Sperre verdrängt ein falsches Kennwort das richtige',
        'accepted.value ?? offered.value',
        'offered.value ?? accepted.value',
      ],
      [
        'Ein falsches Kennwort kommt wieder, sobald das richtige nicht mehr gilt',
        '      offered.write(null);\n',
        '',
      ],
      [
        'Ohne Speicher im Browser ist „Stopp“ nach jeder Unterbrechung weg',
        '    this.value = value;\n',
        '    this.value = quietly(() => sessionStorage.getItem(this.name)) ?? null;\n',
      ],
      ['Ein leerer Schlüssel gilt als einer', "if (key !== '') offer(key);", 'offer(key);'],
      [
        'Jeder Tab des Browsers bekommt den Schlüssel',
        'sessionStorage.setItem(this.name, value)',
        '[sessionStorage, localStorage].forEach((storage) => storage.setItem(this.name, value))',
      ],
      [
        'Ein gesperrter Speicher legt die Seite lahm',
        '  } catch {\n    return undefined;\n',
        '  } catch (error) {\n    throw error;\n',
      ],
    ],
  },
];
