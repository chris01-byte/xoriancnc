/** Alle statischen Bedienertexte der M3-Oberfläche. */

export const de = {
  appName: 'XorianCNC',
  common: {
    unknown: '—',
  },
  connection: {
    connecting: 'Verbindung wird aufgebaut',
    synchronizing: 'Status wird synchronisiert',
    online: 'Verbunden',
    reconnecting: 'Verbindung wird erneuert',
    offline: 'Verbindung unterbrochen',
    lostHint: 'Die Maschine kann weiterhin über ihre Hardware bedient werden.',
  },
  navigation: {
    setup: 'Einrichten',
    execute: 'Ausführen',
    tools: 'Werkzeuge',
    program: 'Programm',
    diagnostics: 'Diagnose',
    configuration: 'Konfiguration',
  },
  machineState: {
    estop: 'Not-Aus aktiv',
    off: 'Maschine aus',
    on: 'Maschine ein',
    homed: 'Referenziert',
  },
  mode: {
    manual: 'Manuell',
    auto: 'Auto-Modus',
    mdi: 'MDI',
  },
  dro: {
    title: 'Positionsanzeige',
    machine: 'Absolut',
    work: 'Relativ',
    dtg: 'Restweg',
    unit: 'mm',
  },
  status: {
    machine: 'Maschine',
    mode: 'Modus',
    wcs: 'WCS',
    tool: 'Werkzeug',
    overrides: 'Overrides',
    feed: 'Vorschub',
    rapid: 'Eilgang',
    spindle: 'Spindel',
    busy: 'Beschäftigt',
    idle: 'Bereit',
    homedAxis: '{axis}: referenziert',
    unhomedAxis: '{axis}: nicht referenziert',
  },
  setup: {
    title: 'Einrichten',
    power: 'Maschine',
    enable: 'Maschine einschalten',
    disable: 'Maschine ausschalten',
    homing: 'Referenzfahrt',
    homeAll: 'Alle Achsen referenzieren',
    homeAxis: 'Achse {axis} referenzieren',
    incrementalJog: 'Inkrementelles Joggen',
    continuousJog: 'Kontinuierliches Joggen',
    step: 'Schrittweite',
    step001: '0,01 mm',
    step01: '0,1 mm',
    step1: '1 mm',
    jogNegative: '{axis} minus',
    jogPositive: '{axis} plus',
    wcs: 'Werkstück-Koordinatensystem',
    selectWcs: 'WCS wählen',
    zeroAxis: 'Achse {axis} nullen',
    zeroConfirmationTitle: 'Nullpunkt bestätigen',
    zeroConfirmationText:
      'Soll die aktuelle Position der Achse {axis} im aktiven WCS {wcs} auf Null gesetzt werden?',
    confirm: 'Nullpunkt setzen',
    cancel: 'Abbrechen',
    unavailable: 'Im aktuellen Maschinenzustand nicht verfügbar',
    continuousHint: 'Gedrückt halten; beim Loslassen wird sofort gestoppt.',
  },
  event: {
    title: 'Meldungen',
    noEvents: 'Keine aktuellen Meldungen',
    commandRejected: 'Kommando abgelehnt',
    dismiss: 'Schließen',
  },
  eventName: {
    error: 'Fehler',
    warning: 'Warnung',
    info: 'Hinweis',
    tool_change_request: 'Werkzeugwechsel erforderlich',
    probe_result: 'Antast-Ergebnis',
    program_complete: 'Programm abgeschlossen',
    unknown: 'Ereignis',
  },
  dialog: {
    close: 'Dialog schließen',
  },
  placeholder: 'Diese Ansicht folgt in einem späteren Meilenstein.',
  commandReasons: {
    estop_active: 'Not-Aus ist aktiv.',
    not_enabled: 'Die Maschine ist nicht eingeschaltet.',
    not_homed: 'Nicht alle Achsen sind referenziert.',
    wrong_mode: 'Das Kommando ist im aktuellen Modus nicht zulässig.',
    busy: 'Die Maschine ist beschäftigt.',
    limit_violation: 'Die angeforderte Bewegung überschreitet eine Maschinenbegrenzung.',
    invalid_params: 'Die Kommando-Parameter sind ungültig.',
    not_found: 'Das Kommando ist nicht verfügbar.',
    internal_error: 'Das Kommando konnte nicht ausgeführt werden.',
    unknown: 'Das Kommando wurde abgelehnt.',
  },
  localErrors: {
    unavailable: 'Kein aktueller Maschinenstatus verfügbar.',
    connectionLost: 'Die Verbindung zum Machine-Service wurde unterbrochen.',
  },
  axis: {
    x: 'X',
    y: 'Y',
    z: 'Z',
  },
} as const;

export function interpolate(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (placeholder, key: string) => {
    const value = values[key];
    return value === undefined ? placeholder : String(value);
  });
}

export function commandReasonText(reason: string): string {
  return de.commandReasons[reason as keyof typeof de.commandReasons] ?? de.commandReasons.unknown;
}

export function eventNameText(name: string): string {
  return de.eventName[name as keyof typeof de.eventName] ?? de.eventName.unknown;
}
