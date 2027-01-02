/** Alle statischen Bedienertexte der Oberfläche. */
import type { ApiEvent, RejectedCommandResponse } from '../api/protocol';

export const de = {
  appName: 'XorianCNC',
  common: {
    unknown: '—',
    on: 'ein',
    off: 'aus',
    cancel: 'Abbrechen',
  },
  hold: {
    long: '1 Sekunde halten',
    early: '1 Sekunde loslassen, dann neu halten',
    alone: 'Nur mit einem Finger halten',
  },
  duration: {
    seconds: 'etwa {seconds} s',
    minutes: 'etwa {minutes} min',
    hours: 'etwa {hours}:{minutes} h',
  },
  connection: {
    connecting: 'Verbindung wird aufgebaut',
    online: 'Verbunden',
    outdated: 'Werte nicht aktuell',
    interrupted: 'Verbindung unterbrochen',
    login: 'Anmeldung nötig',
  },
  /** Das Zustandsfeld: ein Wort und was daraus folgt. */
  machine: {
    login: { title: 'Anmeldung nötig', detail: 'Vorher kommen keine Werte' },
    connecting: { title: 'Verbindet', detail: 'Es kommen noch keine Werte' },
    lost: { title: 'Keine Verbindung', detail: 'Sicher anhalten: Not-Aus' },
    unreadable: { title: 'Nicht lesbar', detail: 'Ob sich etwas bewegt, ist unbekannt' },
    unknown_reference: {
      title: 'Nicht lesbar',
      detail: 'Ob alle Achsen referenziert sind, ist unbekannt',
    },
    failed: { title: 'Störung', detail: 'Die Steuerung ist ausgefallen' },
    estop: { title: 'Not-Aus', detail: 'Entriegeln, dann einschalten' },
    starting: { title: 'Steuerung startet', detail: 'Das dauert wenige Sekunden' },
    off: { title: 'Maschine aus', detail: 'Unter „Einrichten“ einschalten' },
    tool_change: { title: 'Werkzeugwechsel', detail: 'Wartet auf die Bestätigung' },
    homing: { title: 'Referenzfahrt', detail: 'Achsen fahren' },
    probing: { title: 'Antasten', detail: 'Achsen fahren' },
    jogging: { title: 'Joggen', detail: 'Achse fährt' },
    setup: { title: 'Einrichtbetrieb', detail: 'Ein Druck, ein Schritt' },
    program_paused: { title: 'Pause', detail: 'Weiter mit „Fortsetzen“' },
    program: { title: 'Programm läuft', detail: 'Achsen fahren' },
    dry_run: { title: 'Probelauf', detail: 'X und Y fahren' },
    moving: { title: 'Vorgang läuft', detail: 'Achsen können fahren' },
    not_homed: { title: 'Nicht referenziert', detail: 'Referenzfahrt fehlt: {axes}' },
    idle: { title: 'Bereit', detail: 'Achsen stehen' },
  },
  /** Zweite Zeile, solange deshalb niemand einschalten kann. */
  onLimit: 'Endschalter ausgelöst: {axes}',
  needsProofs: 'Zuerst die Inbetriebnahme',
  someoneInside: 'Jemand fasst in die Maschine',
  /** Zweite Zeile für den, der nur zusieht. */
  machineFromAfar: {
    estop: 'Entriegeln nur an der Maschine',
    off: 'Einschalten nur an der Maschine',
    program_paused: 'Weiter nur an der Maschine',
  },
  /** Zweite Zeile dazu: erst die Achsen, dann die Spindel. */
  axesToo: {
    program: 'Achsen fahren, {spindle}',
    dry_run: 'X und Y fahren, {spindle}',
    program_paused: 'Achsen stehen, {spindle}',
    idle: 'Achsen stehen, {spindle}',
    homing: 'Achsen fahren, {spindle}',
    probing: 'Achsen fahren, {spindle}',
    jogging: 'Achse fährt, {spindle}',
    /** Kürzer als oben. Mit „Spindel aus oder im Auslauf“ passt es sonst nicht auf ein kleines Telefon. */
    moving: 'Fahrt möglich, {spindle}',
  },
  /** Dasselbe, solange Z im Probelauf gesperrt ist, aber gerade kein Programm fährt. */
  axesHeld: {
    paused: 'Z gesperrt, {spindle}',
    releasing: 'Z wird entsperrt, {spindle}',
  },
  /** Erst, wie sie eingeschaltet ist, dann, was der Umrichter misst. */
  spindleState: {
    on: { turning: 'Spindel dreht', atRest: 'Spindel ein, aber steht', unmeasured: 'Spindel ein' },
    off: {
      turning: 'Spindel läuft noch aus',
      atRest: 'Spindel steht',
      unmeasured: 'Spindel aus oder im Auslauf',
    },
    /** Statt allem anderen, wenn die Maschine aus ist oder die Referenz fehlt. */
    stillTurning: 'Vorsicht, die Spindel dreht noch',
  },
  stop: {
    label: 'Stopp',
    key: 'Esc',
    underway: 'Hält an …',
    observer: 'Beobachten: Anhalten geht nur an der Maschine.',
    needsLogin: 'Bis zur Anmeldung hält hier nur Not-Aus an.',
  },
  softkeys: 'Tasten dieser Ansicht',
  theme: {
    toDark: 'Zur dunklen Darstellung wechseln',
    toLight: 'Zur hellen Darstellung wechseln',
  },
  connectionLost: {
    title: 'Keine Verbindung zur Maschine',
    since: 'Seit {duration} kommen keine neuen Werte.',
    seconds: '{seconds} Sekunden',
    minutes: '{minutes} Minuten',
    hours: '{hours} Stunden',
    never: 'Es kommen noch keine Werte.',
    hint: 'Was die Maschine gerade tut, ist hier nicht zu sehen. Sie kann sich weiter bewegen. Sicher anhalten lässt sie sich nur mit Not-Aus.',
    retrying: 'Die Verbindung wird ständig neu versucht. Danach geht es hier weiter.',
    reload:
      'Dauert es länger, bitte diese Seite neu laden. Vielleicht hat der Rechner ein neues Zertifikat.',
  },
  pressHint: 'Kurz nichts drücken, dann geht es weiter.',
  stopNotice: {
    undelivered: {
      'program.stop': 'Stopp nicht zugestellt',
      'machine.disable': 'Ausschalten nicht zugestellt',
    },
    unconfirmed: {
      'program.stop': 'Stopp nicht bestätigt',
      'machine.disable': 'Ausschalten nicht bestätigt',
    },
    refused: {
      'program.stop': 'Stopp nicht ausgeführt',
      'machine.disable': 'Ausschalten nicht ausgeführt',
    },
    useEstop: 'Not-Aus benutzen!',
    retrying: 'Sobald die Verbindung steht, wird das nachgeholt.',
    retryingAfterLogin: 'Nach der Anmeldung wird das nachgeholt.',
    dismiss: 'Gelesen',
  },
  unreadable: {
    title: 'Nicht lesbar: {fields}',
    many: '{count} Angaben nicht lesbar, siehe Diagnose',
    everything: 'Der Status der Maschine ist nicht lesbar.',
    hint: 'Alle anderen Angaben stimmen. Die Ursache steht im Protokoll.',
    blind: 'Ob sich etwas bewegt, ist damit unbekannt. Es gehen nur noch Stopp und Ausschalten.',
  },
  statusField: {
    activity: 'Tätigkeit',
    machine_state: 'Maschine',
    mode: 'Modus',
    homed: 'Referenz',
    position: 'Position',
    z_lock: 'Z-Sperre',
    active_wcs: 'WCS',
    origins: 'Nullpunkte',
    tool: 'Werkzeug',
    overrides: 'Overrides',
    spindle: 'Spindel',
    program: 'Programm',
    preview_revision: 'Vorschau',
    active_gcodes: 'Modale G-Codes',
    active_mcodes: 'M-Codes',
    feed_rate_set: 'Vorschub',
    io: 'I/O-Signale',
    probing: 'Taster',
    axes: 'Achsen im Profil',
    link: 'Verbindungen',
    release: 'Freigabekette',
    pending: 'Werkzeugwechsel',
    tool_table_checksum: 'Werkzeugtabelle',
    length_reference: 'Bezugshöhe',
    profile_activation: 'Profilwechsel',
    setup: 'Einrichtbetrieb',
    parking: 'Parkstelle',
    commissioning: 'Inbetriebnahme',
    access: 'Rolle',
  },
  control: {
    startingTitle: 'Steuerung wird gestartet',
    startingHint: 'Das dauert wenige Sekunden. Die Maschine bleibt aus.',
    failedTitle: 'Steuerung ausgefallen',
    failedHint: {
      start:
        'XorianCNC steuert die Maschine gerade nicht. Bewegt sich trotzdem etwas, sofort Not-Aus drücken. Erst die Ursache beheben. Startet die Steuerung danach nicht von selbst, neu starten.',
      operation:
        'Die Freigabekette schaltet Achsen und Spindel ab. Bewegt sich noch etwas, sofort Not-Aus drücken. Nach dem Neustart einschalten, neu referenzieren und die Nullpunkte prüfen.',
    },
    output: 'Letzte Ausgabe von LinuxCNC',
    restart: 'Steuerung neu starten',
  },
  /** Wenn die Oberfläche selbst zerbricht. Dann gibt es auch keine Taste „Stopp“ mehr. */
  crash: {
    title: 'Die Anzeige ist ausgefallen',
    stop: 'Die Maschine macht weiter, was sie gerade tut, auch ein Programm. Anhalten: Not-Aus an der Maschine drücken.',
    reloads: 'Die Anzeige kommt in wenigen Sekunden von selbst wieder.',
    reload: 'Jetzt neu laden',
    details: 'Für einen Fehlerbericht',
  },
  navigation: {
    title: 'Ansichten',
    setup: 'Einrichten',
    execute: 'Ausführen',
    tools: 'Werkzeuge',
    program: 'Programm',
    diagnostics: 'Diagnose',
    configuration: 'Konfiguration',
  },
  dro: {
    title: 'Istwerte',
    simulated: 'Istwerte im Simulator',
    /** Neben einem Hinweis. Zusammen wäre auf einem kleinen Bildschirm beides nicht zu lesen. */
    simulatedShort: 'Simulator',
    system: 'Koordinaten',
    modes: { work: 'Werkstück {wcs}', machine: 'Maschine', measured: 'Strecke' },
    distanceOnly: 'Strecke in mm',
    value: 'Istwert {axis}',
    dtg: 'Restweg',
    homed: 'referenziert',
    notHomed: 'nicht referenziert',
    unit: 'mm',
    shifted: 'verschoben (G52, G92)',
    /** Genullt ist Z mit einer anderen Länge dieses Werkzeugs. */
    zDoubt: 'Z passt nicht zu T{tool}',
    /** Im Probelauf: Was groß dasteht, verlangt nur das Programm. */
    zCalculated: 'Z nur gerechnet',
    zHeld: 'gesperrt bei Maschine {z}',
  },
  technology: {
    title: 'Werkzeug, Vorschub, Spindel',
    tool: 'Werkzeug',
    noTool: 'kein Werkzeug',
    maybe: 'vielleicht {tools}',
    before: 'zuletzt T{tool}?',
    empty: 'leer',
    or: ' oder ',
    length: 'Länge {length}',
    noLength: 'ohne Längenkorrektur',
    zeroedWith: 'beim Nullen {length}',
    /** Im Probelauf wechselt niemand. Darüber steht, was wirklich steckt. */
    ofTheProgram: 'Programm: {tool}, {length}',
    heldBack: 'gesperrt',
    feed: 'Vorschub',
    feedUnit: 'mm/min',
    rapid: 'Eilgang',
    spindle: 'Spindel',
    spindleSet: 'von {set} U/min',
    override: 'Override {name}',
    stale: 'veraltet',
  },
  programState: {
    none: 'Kein Programm',
    loaded: 'Geladen',
    active: 'Aktiv',
    finished: 'Fertig',
    aborted: 'Abgebrochen',
    failed: 'Gestört',
  },
  /** Statt „Fertig“: Nach einem Probelauf ist noch nichts gefräst. */
  rehearsed: 'Nur geprobt',
  access: {
    access_key: {
      title: 'Kein Zugang',
      text: 'Bedienen darf nur, wer den Zugangsschlüssel dieses Rechners hat. Der Bildschirm der Maschine bringt ihn mit. Fehlt er dort, erst alles sicher stillsetzen und dann den Rechner neu starten. In einem anderen Fenster die Adresse öffnen, die der Service beim Start im Terminal zeigt, oder sie hier einfügen.',
      secret: 'Zugangsschlüssel',
      refused: 'Dieser Schlüssel gilt nicht. Nach jedem Neustart des Rechners gibt es einen neuen.',
    },
    password: {
      title: 'Zusehen',
      text: 'Dieses Gerät kann zusehen. Bedienen und anhalten geht nur an der Maschine.',
      secret: 'Kennwort',
      refused: 'Das Kennwort stimmt nicht.',
    },
    submit: 'Anmelden',
    locked:
      'Nach zu vielen falschen Kennwörtern nimmt die Maschine noch {duration} lang keine Anmeldung an.',
    retries: 'Danach meldet sich dieses Gerät von selbst wieder an.',
    failed: 'Keine Antwort auf die Anmeldung. Bitte noch einmal.',
  },
  setup: {
    title: 'Einrichten',
    enable: 'Maschine einschalten',
    disable: 'Maschine ausschalten',
    home: 'Referenzfahrt',
    homeFirst: 'Erst alle referenzieren',
    leaveLimit: 'Vom Endschalter wegfahren',
    needsProofs: 'Inbetriebnahme fehlt',
    /** An einem anderen Gerät verlangt der Bildschirm gerade, Schalter und Drähte anzufassen. */
    someoneInside: 'Gerade wird geprüft',
    setupMode: 'Einrichtbetrieb',
    setupText:
      'Darin fährt eine Achse auch ohne Referenz, je Druck genau einen Schritt und nur langsam. Wo ihr Weg endet, weiß die Steuerung dabei nicht: Anhalten können sie nur die Endschalter, „Stopp“ und Not-Aus. Es darf nichts im Weg sein, auch keine Hand.',
    setupConfirm: 'Einrichtbetrieb einschalten',
    /** In der Titelzeile. Dort ist wenig Platz. */
    setupHint: 'Nur Endschalter halten an',
    setupSpeed: 'Höchstens 2 mm/s. Nach fünf Minuten ohne Druck geht er von selbst aus.',
    moved: 'Seither gefahren (mm)',
    jogging: 'Joggen',
    step: 'Schrittweite',
    millimetres: '{value} mm',
    hold: 'Dauernd',
    perPress: 'je Druck',
    whileHeld: 'solange gehalten',
    speed: 'Geschwindigkeit',
    jog: { plus: '{axis} plus', minus: '{axis} minus' },
    jogShort: { plus: '{axis}+', minus: '{axis}−' },
    keyJog: 'Mit Tasten fahren',
    keyJogHint: 'Pfeil- und Bildtasten fahren',
    origin: 'Nullpunkt',
    selectWcs: 'Koordinatensystem',
    zeroAxis: '{axis} auf 0 setzen',
    zeroTitle: 'Nullpunkt setzen',
    zeroText: 'Danach hat {axis} hier in {wcs} den Wert {value}. Nichts bewegt sich.',
    zeroHere: '{axis} ist hier (mm)',
    zeroWhich: 'In welchem Koordinatensystem?',
    zeroChoose: 'Es sind mehrere in Benutzung. Bitte das richtige wählen.',
    zeroUnknown: 'Die Nullpunkte sind gerade nicht zu lesen.',
    zeroMoved: 'Achse {axis} ist inzwischen verfahren. „Hier“ meint, wo sie jetzt steht.',
    zeroNoNumber: 'Bitte eine Zahl eingeben, etwa -3 oder 0.',
    zeroNotNow: 'Die Maschine muss eingeschaltet, referenziert und in Ruhe sein.',
    measure: 'Strecke messen',
    zeroConfirm: 'Nullpunkt setzen',
    limited: {
      slowly: 'So lange höchstens {limit} mm/min',
      untilKnown: 'Bis feststeht, was steckt, höchstens {limit} mm/min',
      untilTapped: 'Bis jemand den Taster antippt, höchstens {limit} mm/min',
      withProbe: 'Mit dem Taster höchstens {limit} mm/min',
    },
    /** In der Titelzeile. Dort ist wenig Platz. */
    touches: {
      probe: 'Taster berührt etwas: wegfahren',
      toolsetter: 'Messtaster gedrückt: wegfahren',
    },
  },
  parking: {
    title: 'Parken und ausschalten',
    goesUp: 'Z fährt ganz nach oben.',
    goesSideways: 'X fährt auf {x} und Y auf {y}, in Maschinenkoordinaten.',
    goesDown: 'Z fährt langsam auf {z}.',
    then: 'Erst dort geht die Maschine aus.',
    free: 'Auf dem ganzen Weg darf nichts stehen.',
    emptyOnly: 'In der Spindel darf dabei kein Werkzeug stecken.',
    longest: 'Das Werkzeug in der Spindel darf dabei höchstens {length} mm lang sein.',
    toolUnknown:
      'Es steht nicht fest, was in der Spindel steckt. Bitte zuerst unter „Werkzeuge“ mit „Was steckt?“ sagen.',
    unknown: 'Die Parkstelle ist gerade nicht zu lesen.',
  },
  origins: {
    title: 'Nullpunkte',
    system: 'System',
    active: 'gilt',
    program: 'letztes Programm',
    noProgram: 'keines',
    history: 'Letzte Änderungen',
    nothing: 'Noch keine.',
    moved: '{axis} von {before} auf {after}',
    turned: 'Drehung von {before}° auf {after}°',
    takeBack: 'Zurücknehmen',
    takeBackText:
      'Danach liegt {place} wieder bei {values}. Alles andere bleibt. Nichts bewegt sich.',
    angle: 'Drehung {angle}°',
    takeBackConfirm: 'Zurücknehmen',
    causes: {
      button: 'am Bildschirm gesetzt',
      probe: 'angetastet',
      mdi: 'in MDI mit „{detail}“',
      program: 'vom Programm {detail}',
      taken_back: 'zurückgenommen',
      unknown: 'außerhalb der Steuerung',
    },
  },
  homing: {
    title: 'Referenzfahrt',
    which: 'Achsen',
    all: 'Alle Achsen',
    straight: {
      vertical: { plus: '{axis} nach oben', minus: '{axis} nach unten' },
      flat: { plus: '{axis} nach plus', minus: '{axis} nach minus' },
    },
    /** Steht sie schon auf ihrem Schalter, fährt sie zuerst von ihm weg. */
    awayFirst: {
      vertical: {
        plus: '{axis} zuerst nach unten, dann nach oben',
        minus: '{axis} zuerst nach oben, dann nach unten',
      },
      flat: {
        plus: '{axis} zuerst nach minus, dann nach plus',
        minus: '{axis} zuerst nach plus, dann nach minus',
      },
    },
    notNow: 'Gerade ist keine Referenzfahrt möglich.',
    unknown: 'Reihenfolge und Richtung sind gerade nicht zu lesen.',
    switchesUnknown: 'Die Referenzschalter sind gerade nicht zu lesen.',
    loose:
      'Ein Referenzschalter war eben noch ausgelöst und ist es nicht mehr, obwohl nichts fuhr: {axes}. Bitte Schalter und Kabel ansehen, dann den Dialog neu öffnen.',
    onSwitch: 'Referenzschalter schon ausgelöst',
    onSwitchHint:
      'Klemmt der Schalter oder ist er falsch angeschlossen, fährt die Achse bis an ihren Anschlag. Bitte an der Maschine nachsehen.',
    onSwitchChecked: '{axis} steht wirklich auf dem Schalter',
    /** Ohne Referenzschalter fährt nichts. */
    byHand: '{axis} bleibt stehen und gilt dort als referenziert',
    withoutSwitch: 'Achse ohne Referenzschalter',
    withoutSwitchHint:
      'Sie gilt als referenziert, wo sie gerade steht. Steht sie nicht an ihrer Marke, stimmen Verfahrweg und Nullpunkte nicht. Zum Verstellen den Not-Aus drücken, denn sonst halten die Motoren fest. Die Achse von Hand an die Marke drehen, entriegeln und wieder einschalten.',
    atMarkChecked: '{axis} steht genau an ihrer Marke',
    touching: 'Taster ausgelöst',
    touchingHint: {
      up: 'Drückt etwas dagegen, hält die Achse davor nicht an. Besser zuerst nur Z wählen: Das fährt nach oben.',
      byHand:
        'Drückt etwas dagegen, hält die Achse davor nicht an. Besser zuerst Z von Hand nach oben drehen, bei gedrücktem Not-Aus.',
    },
    untouched: {
      probe: 'Den Taster berührt nichts, vielleicht ist sein Kabel ab',
      toolsetter: 'Auf den Messtaster drückt nichts, vielleicht ist er ausgesteckt',
    },
    touchingUnknown: 'Ob der Taster etwas berührt, ist gerade nicht zu lesen.',
    warning:
      'Die Achsen fahren gleich von selbst, vielleicht über den ganzen Verfahrweg. Es darf nichts im Weg sein, auch keine Hand.',
    start: 'Referenzfahrt starten',
  },
  leaveLimit: {
    title: 'Vom Endschalter wegfahren',
    one: '{axis} steht auf einem Endschalter.',
    /** SAFETY: Hängen mehrere Schalter an einem Eingang, weiß nur der Bediener, welche Achse es ist. */
    several:
      'Endschalter ausgelöst: {axes}. Hängen sie an einem Eingang, steht vielleicht nur eine Achse darauf. Bitte zuerst an der Maschine nachsehen, welche es ist, und nur diese wegfahren.',
    oneOfSeveral: 'Steht {axis} auf dem Endschalter:',
    eitherOfSeveral: 'Steht {axis} auf dem Endschalter, die Richtung weg davon wählen:',
    either:
      'Beide Endschalter von {axis} hängen an einem Eingang. Bitte an der Maschine nachsehen, an welchem Ende die Achse steht, und die Richtung weg davon wählen.',
    warning:
      'Die Maschine schaltet sich dabei ein, und die Achse fährt langsam ein kurzes Stück. Es darf nichts im Weg sein, auch keine Hand. Ist ein Schalter ausgelöst, obwohl niemand darauf steht, Schalter und Kabel prüfen.',
    free: 'Kein Endschalter ist mehr ausgelöst. Danach ist eine Referenzfahrt nötig.',
    /** SAFETY: Läuft ihr Antrieb verkehrt herum, führt „weg davon“ weiter darauf. */
    unproven:
      'Wohin {axis} fährt und wo ihre Endschalter sitzen, hat noch niemand nachgewiesen. Sie fährt deshalb nur 1 mm. Bitte genau hinsehen: Drückt sie dabei fester auf den Schalter, läuft ihr Antrieb verkehrt herum, oder der Schalter sitzt am anderen Ende. Dann seinen Strom abschalten und die Achse von Hand wegdrehen.',
    unknown: 'Die Endschalter sind gerade nicht zu lesen.',
  },
  probing: {
    title: 'Antasten',
    choose: 'Was soll der Taster suchen?',
    chooseTool: 'Was soll gemessen werden?',
    kinds: {
      edge: 'Kante',
      surface: 'Oberfläche',
      corner_outside: 'Außenecke',
      corner_inside: 'Innenecke',
      bore: 'Bohrung',
      tool_length: 'Werkzeuglänge',
      calibrate_length: 'Länge des Tasters',
      calibrate_tip: 'Kugel des Tasters',
      calibrate_toolsetter: 'Messtaster einrichten',
    },
    titles: {
      edge: 'Kante antasten',
      surface: 'Oberfläche antasten',
      corner_outside: 'Außenecke antasten',
      corner_inside: 'Innenecke antasten',
      bore: 'Mitte einer Bohrung antasten',
      tool_length: 'Werkzeuglänge messen',
      calibrate_length: 'Länge des Tasters messen',
      calibrate_tip: 'Kugel des Tasters messen',
      calibrate_toolsetter: 'Messtaster einrichten',
    },
    /** Wo der Taster stehen muss und was dann geschieht. */
    how: {
      edge: 'Der Taster steht neben der Kante, seine Kugel um ihren ganzen Durchmesser tiefer als die Oberkante. Er fährt zu ihr hin, höchstens {furthest} mm weit.',
      surface:
        'Der Taster steht über der Fläche. Er fährt senkrecht nach unten, höchstens {furthest} mm weit.',
      corner_outside:
        'Der Taster steht links oder rechts neben dem Teil, nahe der Ecke, seine Kugel um ihren ganzen Durchmesser tiefer als die Oberkante. Er sucht die Kante in X, höchstens {furthest} mm weit, fährt um die Ecke herum und sucht die in Y.',
      corner_inside:
        'Der Taster steht in der Tasche, nahe der Ecke, seine Kugel um ihren ganzen Durchmesser tiefer als die Oberkante. Er sucht die Kante in X und dann die in Y, jeweils höchstens {furthest} mm weit.',
      bore: 'Der Taster steht in der Bohrung, ungefähr in der Mitte, seine Kugel um ihren ganzen Durchmesser tiefer als die Oberkante. Er fährt nach rechts, links, hinten und vorn, jeweils höchstens {furthest} mm weit. Eine rechteckige Tasche geht genauso.',
      tool_length:
        'Z fährt ganz nach oben, dann über den Messtaster, das letzte Stück langsam, und dort hinunter. Danach geht es wieder ganz nach oben.',
      calibrate_length:
        'Der Taster steht über der Fläche, an der die Bezugshöhe gemerkt ist. Er fährt senkrecht nach unten, höchstens {furthest} mm weit.',
      calibrate_tip:
        'Der Taster steht ungefähr in der Mitte eines Rings, dessen Innendurchmesser genau bekannt ist, etwa in einem Kugellager. Der Ring liegt fest und eben. Er fährt nach rechts, links, hinten und vorn, jeweils höchstens {furthest} mm weit.',
      calibrate_toolsetter:
        'Z fährt ganz nach oben, dann über den Messtaster, das letzte Stück langsam, und dort hinunter. Das braucht einmal ein Werkzeug, dessen Länge in der Tabelle stimmt. Danach misst der Messtaster alle anderen.',
    },
    reference: 'Bezugshöhe: {reference}.',
    knownLength:
      'Eingerichtet wird mit T{tool} ({type}). Es steht mit {length} mm in der Tabelle. Stimmt das genau, und steckt es wirklich?',
    measuredTool:
      'Gemessen wird T{tool} ({type}), laut Tabelle {length} mm lang. Steckt es wirklich?',
    side: 'Wo liegt das Teil, vom Taster aus?',
    sides: { left: 'links', right: 'rechts', front: 'vorn', back: 'hinten' },
    corner: {
      corner_outside: 'An welcher Ecke des Teils steht er?',
      corner_inside: 'In welcher Ecke der Tasche steht er?',
    },
    corners: {
      left: { back: 'hinten links', front: 'vorn links' },
      right: { back: 'hinten rechts', front: 'vorn rechts' },
    },
    /** Zuerst sucht er in X. Wie weit es in Y bis zur Ecke ist, sieht nur der Bediener. */
    distance: {
      plus: 'So weit steht er höchstens hinter der vorderen Kante (mm)',
      minus: 'So weit steht er höchstens vor der hinteren Kante (mm)',
      unknown: 'So weit steht er in Y höchstens von der Ecke weg (mm)',
    },
    ring: 'Innendurchmesser des Rings (mm)',
    /** Ein Planfräser ist in der Mitte hohl, ein Bohrer hat dort seine Spitze. */
    lowest: {
      question: 'T{tool} ist breiter als die Tastfläche. Wo ist es am tiefsten?',
      center: 'in der Mitte, etwa Bohrer, Senker, Kugel- oder V-Nutfräser',
      edge: 'außen an den Schneiden, etwa Planfräser oder Schaftfräser',
    },
    turnTooth: {
      plus: 'Bitte die Spindel von Hand drehen, bis eine Schneide genau nach rechts zeigt.',
      minus: 'Bitte die Spindel von Hand drehen, bis eine Schneide genau nach links zeigt.',
    },
    toothIsThere: 'Eine Schneide zeigt dorthin',
    touches: {
      probe: 'Der Taster berührt noch etwas. Bitte wegfahren, am besten nach oben.',
      toolsetter: 'Auf den Messtaster drückt noch etwas. Bitte wegfahren, am besten nach oben.',
    },
    warning: 'Die Achsen fahren gleich von selbst. Es darf nichts im Weg sein, auch keine Hand.',
    moved:
      'Die Achsen sind inzwischen verfahren. Bitte nachsehen, wo der Taster steht. Gleich fahren sie von selbst.',
    start: 'Antasten starten',
    startMeasuring: 'Messen starten',
    measureTool: 'T{tool} messen',
    setUpWith: 'Mit T{tool} einrichten',
    back: 'Zurück',
    running: 'Die Achsen fahren. Zum Anhalten „Stopp“ oben rechts drücken.',
    signal: { probe: 'Taster', toolsetter: 'Messtaster' },
    prove: {
      probe:
        'Bitte den Taster einmal mit dem Finger antippen. Erst dann steht fest, dass sein Signal ankommt.',
      toolsetter:
        'Bitte den Messtaster einmal mit dem Finger drücken. Erst dann steht fest, dass sein Signal ankommt.',
    },
    why: {
      unknown: 'Was der Taster meldet, ist gerade nicht zu lesen.',
      noPosition: 'Wo die Achsen stehen, ist gerade nicht zu lesen.',
      noProbe:
        'Im Profil dieser Maschine steht kein Taster. Wie man einen einträgt, steht im Wiki unter „Antasten“.',
      neither:
        'Im Profil dieser Maschine steht weder ein Taster noch ein Messtaster. Wie man sie einträgt, steht im Wiki unter „Antasten“.',
      noToolsetter:
        'Im Profil dieser Maschine steht kein Messtaster. Wie man einen einträgt, steht im Wiki unter „Antasten“.',
      notNow: 'Die Maschine muss eingeschaltet, referenziert und in Ruhe sein.',
      tellFirst: 'Zuerst unter „Werkzeuge“ bei „Was steckt?“ angeben, was in der Spindel steckt.',
      needsProbe: 'Dafür muss T{tool} stecken, der Taster. Laut Steuerung steckt T{number}.',
      needsProbeEmpty:
        'Dafür muss T{tool} stecken, der Taster. Laut Steuerung ist die Spindel leer.',
      needsTool: 'Laut Steuerung ist die Spindel leer. Hier braucht es ein Werkzeug.',
      isTheProbe:
        'T{tool} ist der Taster. Er gehört nicht auf den Messtaster, seine Länge misst er an der Fläche mit der Bezugshöhe.',
      spindleOn: 'Die Spindel ist eingeschaltet. Bitte zuerst ausschalten.',
      spindleTurning: 'Die Spindel dreht noch.',
      tripped: {
        probe: 'Der Taster ist ausgelöst. Bitte zuerst wegfahren, bis er frei ist.',
        toolsetter: 'Der Messtaster ist ausgelöst. Liegt etwas darauf?',
      },
      notSetUp:
        'Der Messtaster ist noch nicht eingerichtet. Das braucht einmal ein Werkzeug, dessen Länge stimmt.',
      noHeight:
        'Es ist keine Bezugshöhe gemerkt. Zuerst mit der leeren Spindel oder einem Werkzeug, dessen Länge stimmt, eine Fläche berühren und unter „Bezugshöhe“ merken.',
      choose: 'Bitte wählen, wo das Teil liegt.',
      chooseCorner: {
        corner_outside: 'Bitte wählen, an welcher Ecke des Teils er steht.',
        corner_inside: 'Bitte wählen, in welcher Ecke der Tasche er steht.',
      },
      chooseLowest: 'Bitte wählen, wo das Werkzeug am tiefsten ist.',
      turnTooth: {
        plus: 'Zuerst eine Schneide nach rechts drehen und das bestätigen.',
        minus: 'Zuerst eine Schneide nach links drehen und das bestätigen.',
      },
      noDistance: 'Bitte einen Abstand von 2 bis 100 mm eingeben.',
      noRing: 'Bitte den Innendurchmesser eingeben, 5 bis 200 mm.',
    },
    /** Auf der Taste, wenn es ihn an dieser Maschine nicht gibt. */
    missing: 'nicht im Profil',
    last: 'Letztes Ergebnis: {kind}, {moment}',
    inAxis: '{kind} in {axis}',
    failed: 'Nichts gemessen',
    again: 'Noch einmal',
    gone: 'Dieses Ergebnis gilt nicht mehr. Bitte noch einmal messen.',
    measured: 'Gemessen',
    inMachine: '{axis} in der Maschine',
    millimetres: '{value} mm',
    diameter: 'Durchmesser in Y',
    here: '{axis} ist dort (mm)',
    applyText: 'Danach gilt an der gemessenen Stelle in {wcs}: {values}. Nichts bewegt sich.',
    apply: 'Nullpunkt setzen',
    length: 'Länge von T{tool}',
    tip: 'Die Kugel von T{tool} wirkt',
    inTable: 'In der Tabelle',
    difference: 'Unterschied',
    save: 'In die Tabelle übernehmen',
    setUp: 'Der Messtaster ist eingerichtet. Ab jetzt misst er Werkzeuglängen.',
    shifted: {
      higher: 'Er liegt {shift} mm höher als beim letzten Mal.',
      lower: 'Er liegt {shift} mm tiefer als beim letzten Mal.',
      same: 'Er liegt genauso hoch wie beim letzten Mal.',
    },
  },
  event: {
    title: 'Meldungen',
    unread: '{count} neue Meldungen',
    oneUnread: '1 neue Meldung',
    noEvents: 'Keine Meldungen',
    rejected: 'Kommando abgelehnt: {reason}',
    gap: 'Davor fehlen Meldungen. Alle stehen im Protokoll unter „Diagnose“.',
    gapFromAfar: 'Davor fehlen Meldungen. Alle stehen im Protokoll an der Maschine.',
    fromLinuxCnc: '{title} von LinuxCNC',
  },
  severity: {
    error: 'Fehler',
    warning: 'Warnung',
    info: 'Hinweis',
  },
  eventName: {
    program_ended: 'Programmende',
    deadman_stop: 'Jog angehalten',
    spindle_drive_fault: 'Umrichterfehler',
    control_failed: 'Steuerung ausgefallen',
  },
  dialog: {
    close: 'Schließen',
  },
  configuration: {
    title: 'Konfiguration',
    accessTitle: 'Konfiguration öffnen',
    accessText:
      'Profiländerungen können einen Neustart von LinuxCNC auslösen. Konfigurationsansicht wirklich öffnen?',
    accessConfirm: 'Konfiguration öffnen',
    expert: 'Expertenmodus',
    profiles: 'Profile und Entwürfe',
    profilesKey: 'Profile',
    noProfiles: 'Keine gespeicherten Profile verfügbar.',
    resume: 'Entwurf fortsetzen',
    newDraft: 'Entwurf aus Profil erstellen',
    newProfile: 'Neues Profil anlegen',
    reuse: 'Wieder verwenden',
    reload: 'Noch einmal laden',
    discardTitle: 'Änderungen aufgeben?',
    discardText: 'In „{name}“ ist etwas geändert und noch nicht gespeichert. Das geht verloren.',
    discard: 'Aufgeben und öffnen',
    isTaken:
      'Unter „{name}“ liegt schon ein anderer Entwurf. Bitte einen anderen Namen nehmen, oder ihn zuerst öffnen.',
    isOutdated:
      '„{name}“ wurde inzwischen an anderer Stelle geändert. Bitte in der Liste neu öffnen oder unter einem anderen Namen speichern.',
    isProtected:
      '„{name}“ gilt oder galt schon einmal und lässt sich nicht ändern. Bitte einen Entwurf daraus erstellen oder einen anderen Namen nehmen.',
    changedMeanwhile:
      'Während der Prüfung hat jemand das Profil geändert. Bitte noch einmal prüfen.',
    active: 'aktiv',
    draft: 'Entwurf',
    changedByHand: 'von Hand geändert',
    fileMissing: 'Datei fehlt oder ist unlesbar',
    delete: 'Löschen',
    deleteTitle: 'Entwurf löschen',
    deleteText: 'Soll der Entwurf „{name}“ endgültig gelöscht werden?',
    deleteChanged:
      '„{name}“ wurde geändert, seit diese Liste geladen ist. Beim Löschen gehen auch diese Änderungen verloren.',
    deleteConfirm: 'Entwurf löschen',
    machineKeeps: 'Danach gilt, was an der Maschine „{name}“ schon eingerichtet ist: {parts}.',
    machineIsNew:
      'An der Maschine „{name}“ ist noch nichts eingerichtet: keine Werkzeuge, kein Nullpunkt, kein Nachweis.',
    machineProofs: '{count} Nachweise der Inbetriebnahme',
    machineTool: '1 Werkzeug',
    machineTools: '{count} Werkzeuge',
    machineToolsUnknown: 'eine Werkzeugtabelle, die nicht zu lesen ist',
    machineZeros: 'Nullpunkte in {systems}',
    machineNoZeros: 'kein Nullpunkt',
    identity: 'Ist es dieselbe Maschine?',
    sameMachine: 'Ja, sie heißt nur anders',
    otherMachine: 'Nein, eine andere',
    loading: 'Profile werden geladen …',
    profileName: 'Profilname',
    boards: { '7i76e': '7i76E / 7i76EU', '7i95': '7i95 / 7i95T', '7i96s': '7i96S' },
    detect: 'Karte suchen',
    previous: 'Zurück',
    next: 'Weiter',
    saveDraft: 'Entwurf speichern',
    stored: 'gespeichert',
    notStored: 'nicht gespeichert',
    /** Solange nichts geöffnet ist, gibt es auf den Seiten daneben nichts zu sehen. */
    chooseFirst: 'Zuerst etwas öffnen',
    chooseHint:
      'Zuerst wählen: das geltende Profil ändern, einen Entwurf fortsetzen oder neu beginnen.',
    checking: 'Das Profil wird geprüft …',
    notChecked: 'Das Profil hat sich geändert und ist noch nicht geprüft.',
    checkAgain: 'Noch einmal prüfen',
    knownWarnings: 'Schon für das geltende Profil bestätigt',
    validation: 'Validierung',
    valid: 'Profil ist vollständig und gültig. Aktivieren geht nur bei ausgeschalteter Maschine.',
    invalid: 'Profil ist noch nicht gültig.',
    warnings: 'Warnungen zu diesem Profil',
    warningsHint:
      'Das Profil ist gültig, hat aber Folgen, die man kennen muss. Bitte jeden Punkt lesen und einzeln bestätigen. Aktivieren geht nur bei ausgeschalteter Maschine.',
    validate: 'Prüfen und aktivieren',
    diff: 'Änderungen gegenüber aktivem Profil',
    noDiff: 'Keine Abweichung zum aktiven Profil.',
    unknownDiff: 'Womit das aktive Profil aktiviert ist, ist nicht bekannt. Bitte ganz lesen.',
    unknownText:
      'Seine Datei fehlt oder ist unlesbar, und womit es aktiviert wurde, ist nicht bekannt. Bitte ein anderes Profil aktivieren oder die Datei aus einer Sicherung zurückholen.',
    apply: 'Profil „{name}“ aktivieren',
    notActivated: 'Profil „{name}“ ist nicht aktiviert. {message}',
    maybeActivated: 'Ob Profil „{name}“ jetzt gilt, ist offen. {message}',
    inForce: 'Zurzeit gilt das Profil „{name}“.',
    inForceAsHere: 'Zurzeit gilt das Profil „{name}“, genau wie es hier steht.',
    inForceButOther: 'Zurzeit gilt das Profil „{name}“, aber mit anderen Werten als hier.',
    inForceChanged:
      'Zurzeit gilt das Profil „{name}“, so wie es zuletzt aktiviert wurde. Seither hat jemand die Datei von Hand geändert. Was jetzt darin steht, gilt erst nach dem Aktivieren.',
    inForceMissing:
      'Zurzeit gilt das Profil „{name}“, so wie es zuletzt aktiviert wurde. Seine Datei fehlt oder ist unlesbar, und nach dem nächsten Start bleibt die Steuerung damit aus. Bitte einen Entwurf aus dem Profil erstellen und ihn aktivieren.',
    wasInForce: 'Zuletzt galt das Profil „{name}“. Die Steuerung läuft gerade nicht.',
    noneInForce: 'Zurzeit gilt noch kein Profil. Die Steuerung bleibt aus.',
    hasNewWarnings: 'Es gibt dazu Warnungen, die noch niemand bestätigt hat.',
    activation: {
      starting: 'Profil „{name}“ wird aktiviert, die Steuerung startet neu …',
      ready: 'Profil „{name}“ ist aktiv. {message}',
      rolled_back:
        'Profil „{name}“ ließ sich nicht starten: {message} Das vorherige Profil läuft wieder.',
      failed:
        'Profil „{name}“ ließ sich nicht starten: {message} Auch das vorherige startet nicht, keine Steuerung ist aktiv.',
    },
    error: 'Profilaktion fehlgeschlagen: {message}',
    expertHint:
      'TOML direkt bearbeiten. Vor der Aktivierung werden Schemafehler und Diff angezeigt.',
  },
  /** Die Seiten, auf denen jemand ein Maschinenprofil ausfüllt (ADR-0042). */
  /** Seite „Sicherung“ der Konfiguration (ADR-0033). */
  backup: {
    title: 'Sicherung',
    text: 'Eine Sicherung enthält alles, was auf dieser Maschine eingerichtet ist: Profile, Nullpunkte, Werkzeuge, Nachweise der Inbetriebnahme, Programme und Protokoll. Ein Kennwort steht nie darin.',
    advice:
      'Am besten nach der Inbetriebnahme und vor jedem Umbau auf einen USB-Stick. Vor jedem Update sichert sich die Maschine außerdem selbst.',
    save: 'Sicherung speichern',
    restore: 'Sicherung zurückspielen',
    working: 'Einen Augenblick …',
    planTitle: 'Diese Sicherung zurückspielen?',
    from: 'Maschine „{machine}“, gesichert am {time} Uhr von Version {release}.',
    otherMachine: 'Sie stammt von einer anderen Maschine als der, die gerade gilt.',
    profile: 'Statt des Profils „{before}“ gilt danach „{after}“.',
    noProfile: 'keines',
    areas: {
      profiles: 'Profile',
      programs: 'Programme',
      tools: 'Werkzeuge',
      zero_points: 'Nullpunkte',
    },
    new: 'neu: {names}',
    changed: 'danach anders: {names}',
    gone: 'danach weg: {names}',
    more: '{names} und {count} weitere',
    nothing: 'Profile, Nullpunkte, Werkzeuge und Programme sind schon genau so.',
    proofs: {
      kept: 'Die Nachweise der Inbetriebnahme bleiben, wie sie heute sind.',
      missing:
        'Nachweise der Inbetriebnahme kommen keine mit, denn die Sicherung stammt von einer anderen Maschine. Sie ist danach neu in Betrieb zu nehmen.',
      taken_over: 'Die Nachweise der Inbetriebnahme kommen aus der Sicherung.',
    },
    halLines:
      'Die eigenen HAL-Zeilen in der Sicherung sind andere als auf diesem Rechner. Hier bleiben sie, wie sie sind. Zurück holt sie nur „sudo xoriancnc restore“ am Textbildschirm.',
    asksAgain:
      'Die Steuerung startet dabei neu. Danach fragt der Startdialog nach jedem Nullpunkt, denn seit der Sicherung kann jemand umgespannt haben.',
    keeps: 'Was jetzt gilt, wird vorher ebenfalls gesichert.',
    confirm: 'Zurückspielen',
    restarting:
      'Die Steuerung startet neu, danach gilt die Sicherung. Der Stand von eben liegt auf dieser Maschine unter {name}.',
  },
  /** USB-Sticks am Rechner der Maschine (ADR-0033). Auf anderen Geräten fragt der Browser selbst. */
  sticks: {
    called: 'USB-Stick „{label}“',
    none: 'Bitte einen USB-Stick in den Rechner der Maschine stecken.',
    nothing: {
      backup: 'Darauf liegt keine Sicherung.',
      program: 'Darauf liegt kein Programm (.ngc, .nc, .cnc, .tap, .gcode oder .txt).',
    },
    tooMany: 'Auf dem Stick liegt zu viel für diese Liste. Ein Teil fehlt hier.',
    saveTitle: 'Auf einen USB-Stick speichern',
    free: '{size} frei',
    full: 'zu wenig Platz, nur {size} frei',
    readOnly: 'schreibgeschützt',
    writing: 'Wird geschrieben und geprüft. Den Stick noch stecken lassen.',
    saved: '„{name}“ ist gespeichert und geprüft. Der Stick darf jetzt heraus.',
    done: 'Fertig',
  },
  profile: {
    title: 'Angaben',
    pages: {
      machine: 'Maschine',
      axes: 'Achsen',
      drives: 'Antriebe',
      switches: 'Schalter',
      homing: 'Referenz',
      spindle: 'Spindel',
      feelers: 'Taster',
      extras: 'Extras',
    },
    pageState: {
      done: 'vollständig',
      missing: 'noch offen',
      wrong: 'stimmt noch nicht',
      unused: 'nicht nötig',
    },
    perAxis: 'Je Achse',
    stillMissing: 'fehlt',
    wrong: 'Erwartet: {expected}. {message}',
    wrongTime: 'Erwartet: {expected}. So steht es im Datenblatt des Antriebs.',
    noNumberAt: 'Bitte bei „{label}“ eine Zahl eingeben. Sonst bliebe die alte stehen.',
    ambiguous:
      '„{text}“ kann zweierlei heißen. Tausender bitte ohne Punkt schreiben, Nachkommastellen mit einem Komma.',
    reading: 'Die Angaben werden gelesen …',
    unreadable:
      'Die Angaben lassen sich nicht lesen. {reason} Im Expertenmodus stehen sie im Wortlaut.',
    otherPlace: 'Stimmt noch nicht: {label}. {text}',
    contacts: { normally_closed: 'Öffner', normally_open: 'Schließer' },
    straight: 'normal',
    inverted: 'umgekehrt',
    yes: 'ja',
    no: 'nein',
    unknown: 'unbekannt',
    notHere: '—',
    onlyWithCard: 'Im Simulator gibt es keine Karte und damit weder Antriebe noch Schalter.',
    controllers: { mesa: 'Mesa-Karte', sim: 'Simulator' },
    homing: { switch: 'Schalter', manual: 'Von Hand' },
    ways: { minus: 'minus', plus: 'plus' },
    outputs: { analog: '0 bis 10 V', step_dir: 'Takt', on_off: 'Nur ein/aus' },
    named: { spinena: 'SPINENA', spindir: 'SPINDIR' },
    calculate: 'Berechnen',
    takeBack: 'Zurücknehmen',
    here: 'Jetzige Stelle übernehmen',
    sections: {
      probe: 'Taster in der Spindel',
      toolsetter: 'Messtaster auf dem Tisch',
      parking: 'Parkstelle',
      coolant: 'Kühlung',
      clock: 'Takt für die Spindel',
    },
    /** Davor in Meldungen, wo zwei Abschnitte dieselbe Angabe haben. */
    places: {
      probe: 'Taster',
      toolsetter: 'Messtaster',
      parking: 'Parkstelle',
      'spindle.step_dir': 'Takt für die Spindel',
    },
    /** So heißt jede Angabe, nach ihrer Stelle im Profil. Ein Stern steht für die Achse. */
    fields: {
      name: 'Name des Profils',
      'machine.name': 'Name der Maschine',
      'controller.type': 'Steuerung',
      'controller.board': 'Karte',
      'controller.ip': 'Adresse der Karte',
      'safety.estop_feedback': 'Not-Aus-Rückmeldung',
      'axes.*.travel_min_mm': 'Kleinste Stelle',
      'axes.*.travel_max_mm': 'Größte Stelle',
      'axes.*.max_velocity_mm_min': 'Schnellste Fahrt',
      'axes.*.max_accel_mm_s2': 'Beschleunigung',
      'axes.*.holds_without_power': 'Hält ohne Strom',
      'axes.*.drive': 'Antrieb',
      'axes.*.drive.channel': 'Schrittkanal',
      'axes.*.drive.steps_per_mm': 'Schritte je mm',
      'axes.*.drive.reverse': 'Andersherum',
      'axes.*.drive.pulse_ns': 'Puls mindestens',
      'axes.*.drive.pause_ns': 'Pause mindestens',
      'axes.*.drive.dir_setup_ns': 'Richtung davor',
      'axes.*.drive.dir_hold_ns': 'Richtung danach',
      'axes.*.drive.enable': 'Freigabe-Ausgang',
      'axes.*.drive.fault': 'Störungs-Eingang',
      'axes.*.switches': 'Schalter',
      'axes.*.switches.min': 'Endschalter minus',
      'axes.*.switches.max': 'Endschalter plus',
      'axes.*.switches.home': 'Referenzschalter',
      'axes.*.homing': 'Referenzfahrt',
      'axes.*.homing.method': 'Referenz über',
      'axes.*.homing.sequence': 'Reihenfolge',
      'axes.*.homing.direction': 'Sucht nach',
      'axes.*.homing.velocity_mm_min': 'Sucht mit',
      'axes.*.homing.backoff_mm': 'Danach weg vom Schalter',
      'axes.*.homing.at_mm': 'Marke steht bei',
      'spindle.rpm_min': 'Kleinste Drehzahl',
      'spindle.rpm_max': 'Größte Drehzahl',
      'spindle.output': 'Drehzahl über',
      'spindle.enable': 'Ausgang „Ein“',
      'spindle.reverse': 'Ausgang „Links herum“',
      'spindle.spinup_s': 'Hochlauf',
      'spindle.at_speed': 'Eingang „Drehzahl erreicht“',
      'spindle.fault': 'Eingang „Störung“',
      'spindle.step_dir.channel': 'Schrittkanal',
      'spindle.step_dir.steps_per_rev': 'Schritte je Umdrehung',
      'spindle.step_dir.pulse_ns': 'Puls mindestens',
      'spindle.step_dir.pause_ns': 'Pause mindestens',
      'spindle.step_dir.dir_setup_ns': 'Richtung davor',
      'spindle.step_dir.dir_hold_ns': 'Richtung danach',
      'coolant.flood': 'Ausgang Flutkühlung',
      'coolant.mist': 'Ausgang Kühlnebel',
      'probe.tool': 'Werkzeugnummer',
      'probe.input': 'Eingang des Tasters',
      'probe.overtravel_mm': 'Gibt nach um',
      'probe.fast_feed_mm_min': 'Sucht schnell mit',
      'probe.fine_feed_mm_min': 'Misst genau mit',
      'probe.max_search_distance_mm': 'Sucht höchstens',
      'probe.retract_distance_mm': 'Hebt dazwischen ab um',
      'toolsetter.x_mm': 'Mitte in X',
      'toolsetter.y_mm': 'Mitte in Y',
      'toolsetter.plate_diameter_mm': 'Tastfläche breit',
      'toolsetter.input': 'Eingang des Messtasters',
      'toolsetter.overtravel_mm': 'Gibt nach um',
      'toolsetter.fast_feed_mm_min': 'Sucht schnell mit',
      'toolsetter.fine_feed_mm_min': 'Misst genau mit',
      'toolsetter.retract_distance_mm': 'Hebt dazwischen ab um',
      'parking.x_mm': 'X',
      'parking.y_mm': 'Y',
      'parking.z_mm': 'Höhe der leeren Spindel',
      'parking.max_tool_mm': 'Längstes Werkzeug dabei',
    },
    units: {
      mm: 'mm',
      speed: 'mm/min',
      acceleration: 'mm/s²',
      time: 'µs',
      seconds: 's',
      turns: 'U/min',
    },
    /** Steht unten, sobald jemand das Feld antippt. */
    help: {
      intro:
        'Ein Feld antippen, dann steht hier, was es bedeutet. Was noch fehlt, ist gelb umrandet. Nichts davon ändert die Maschine, bevor jemand das Profil aktiviert.',
      contact:
        'Öffner: Es fließt Strom, solange niemand den Schalter betätigt. Reißt der Draht ab, hält die Maschine an. Schließer: Strom fließt erst beim Betätigen, und einen abgerissenen Draht merkt niemand.',
      inverted:
        'Umgekehrt heißt: Der Motor bekommt Strom, solange der Ausgang aus ist. So steht es im Datenblatt mancher Antriebe.',
      name: 'Unter diesem Namen liegt der Entwurf in der Liste. Klein geschrieben, ohne Umlaute.',
      'machine.name':
        'So heißt die Maschine am Bildschirm. Derselbe Name heißt: dieselbe Maschine. Nullpunkte, Werkzeuge und Nachweise gelten dann weiter.',
      'controller.type':
        'An einer Mesa-Karte hängt eine echte Fräse. Der Simulator ist zum Ausprobieren und bewegt nichts.',
      'controller.board': 'Der Name steht auf der Karte.',
      'controller.ip':
        'Wie an der Karte mit den Steckbrücken eingestellt, oft 192.168.1.121 oder 10.10.10.10. Der Rechner braucht an diesem Kabel eine Adresse aus demselben Netz.',
      'safety.estop_feedback':
        'An diesem Eingang meldet die Not-Aus-Kette, dass sie geschlossen ist. Die Steuerung sieht den Not-Aus damit nur. Abschalten muss ihn die Hardware.',
      'axes.*.travel_min_mm':
        'Bis hierher darf die Achse fahren, in Maschinenkoordinaten. Bei X und Y meist 0. Sie soll kurz vor dem Endschalter halten, nicht darauf.',
      'axes.*.travel_max_mm':
        'Das andere Ende. An der Maschine messen, nicht aus dem Prospekt nehmen. Bei Z steht hier 0: Die Null liegt ganz oben.',
      'axes.*.max_velocity_mm_min':
        'So schnell fährt die Achse im Eilgang. Mit etwa 1000 beginnen und erst steigern, wenn alles geprüft ist.',
      'axes.*.max_accel_mm_s2':
        'So hart fährt sie an und bremst. Mit etwa 100 beginnen. Zu viel, und ein Schrittmotor verliert Schritte, ohne dass es jemand merkt.',
      'axes.*.holds_without_power':
        'Ob Z stehen bleibt, wenn der Strom weg ist. Die Inbetriebnahme misst es und trägt es ein. Bis dahin „unbekannt“ lassen.',
      'axes.*.drive.channel':
        'An diesem Schrittausgang der Karte hängt der Antrieb. Gezählt wird ab 0, STEP0 ist also 0.',
      'axes.*.drive.steps_per_mm':
        'So viele Schritte braucht der Antrieb für einen Millimeter. Die Taste „…“ daneben rechnet es aus, und die Inbetriebnahme misst nach.',
      'axes.*.drive.reverse':
        'Kehrt die Fahrtrichtung um. Ob es nötig ist, zeigt die Inbetriebnahme. Bis dahin „nein“ wählen.',
      'axes.*.drive.pulse_ns':
        'So lang muss ein Schritt mindestens anliegen. Im Datenblatt des Antriebs oft „pulse width“ oder „high level“. 1 µs sind 1000 ns.',
      'axes.*.drive.pause_ns':
        'So lang muss die Lücke bis zum nächsten Schritt mindestens sein. Im Datenblatt oft „low level“.',
      'axes.*.drive.dir_setup_ns':
        'So lange vor einem Schritt muss die Richtung feststehen. Im Datenblatt „DIR setup“.',
      'axes.*.drive.dir_hold_ns':
        'So lange nach einem Schritt muss sie noch anliegen. Im Datenblatt „DIR hold“.',
      'axes.*.drive.enable':
        'Dieser Ausgang gibt dem Motor Strom, sobald die Maschine an ist. Leer heißt: Er hat immer Strom. Bei Z ist das besser, sonst sinkt sie nach dem Ausschalten vielleicht ab.',
      'axes.*.drive.fault':
        'Hier meldet der Antrieb eine Störung, oft heißt die Klemme ALM. Leer heißt: Er meldet keine, und niemand merkt es.',
      'axes.*.switches.min':
        'Löst er aus, geht die ganze Maschine aus. Leer heißt: Dort ist keiner. Mehrere dürfen hintereinander an einem Eingang hängen, dann überall dieselbe Nummer eintragen.',
      'axes.*.switches.max': 'Wie der Endschalter am anderen Ende.',
      'axes.*.switches.home':
        'An ihm findet die Achse ihre Null. Es darf derselbe Eingang sein wie beim Endschalter auf dieser Seite.',
      'axes.*.homing.method':
        'Schalter: Die Achse sucht ihren Referenzschalter. Von Hand: Jemand stellt sie an eine Marke, und dort gilt sie als referenziert.',
      'axes.*.homing.sequence':
        'Die kleinste Nummer fährt zuerst, gleiche fahren zusammen. Z sollte die erste sein, damit das Werkzeug aus dem Teil ist.',
      'axes.*.homing.direction':
        'Auf dieser Seite sitzt ihr Schalter. Bei Z ist das plus, also oben.',
      'axes.*.homing.velocity_mm_min': 'So schnell sucht sie ihn. Mit etwa 200 beginnen.',
      'axes.*.homing.backoff_mm':
        'So weit fährt sie danach wieder weg. Es muss reichen, damit der Schalter wieder frei ist. Leer heißt 1 mm.',
      'axes.*.homing.at_mm':
        'Dort steht die Achse, wenn sie an ihrer Marke steht, in Maschinenkoordinaten.',
      'spindle.rpm_min':
        'Langsamer darf sie nicht laufen. Viele Spindeln werden unter einigen Tausend zu heiß. Darf sie, 0.',
      'spindle.rpm_max': 'So schnell dreht sie, wenn der Umrichter das volle Signal bekommt.',
      'spindle.output':
        'So sagt die Karte dem Umrichter die Drehzahl: mit einer Spannung, mit einem Takt oder gar nicht. Die 7i95 hat keinen Ausgang für eine Spannung.',
      'spindle.enable': 'Dieser Ausgang schaltet die Spindel ein.',
      'spindle.reverse':
        'Dieser Ausgang lässt sie links herum laufen. Leer heißt: Sie darf nur rechts herum.',
      'spindle.spinup_s':
        'So lange braucht sie bis zur größten Drehzahl, mit der Uhr gemessen. So lange wartet die Steuerung beim Anlaufen und beim Auslaufen.',
      'spindle.at_speed':
        'Hier meldet der Umrichter, dass sie ihre Drehzahl hat. Leer, wenn er das nicht kann. Dann wartet die Steuerung den Hochlauf ab.',
      'spindle.fault': 'Hier meldet der Umrichter eine Störung. Leer, wenn er keine meldet.',
      'spindle.step_dir.channel': 'An diesem Schrittausgang hängt der Takteingang des Umrichters.',
      'spindle.step_dir.steps_per_rev':
        'So viele Takte sind eine Umdrehung, wie am Umrichter eingestellt.',
      'coolant.flood': 'Leer, wenn es keine gibt.',
      'coolant.mist': 'Leer, wenn es keinen gibt.',
      'probe.tool':
        'Unter dieser Nummer steht der Taster in der Werkzeugtabelle. Damit läuft die Spindel nie an. 99 ist üblich.',
      'probe.input':
        'Berührt er etwas, meldet er es hier. Ein Öffner ist besser: Ist sein Kabel ab, sieht es aus wie eine Berührung, und nichts fährt weiter.',
      'probe.overtravel_mm':
        'So weit lässt er sich eindrücken, bevor er Schaden nimmt. Im Datenblatt den kleinsten Wert nehmen.',
      'probe.fast_feed_mm_min':
        'So schnell sucht die Achse zuerst. Was zu schnell ist, rechnet der Service aus.',
      'probe.fine_feed_mm_min': 'So langsam tastet sie danach noch einmal an. Das ist die Messung.',
      'probe.max_search_distance_mm': 'Findet sie auf diesem Weg nichts, hält sie an.',
      'probe.retract_distance_mm': 'So weit fährt sie zwischen den beiden Suchen zurück.',
      'toolsetter.x_mm':
        'Mitte seiner Tastfläche, in Maschinenkoordinaten. Mit „Jetzige Stelle übernehmen“ muss die Spindel genau darüber stehen.',
      'toolsetter.plate_diameter_mm': 'So breit ist seine Tastfläche.',
      'parking.x_mm':
        'Dorthin fahren X und Y vor dem Ausschalten, in Maschinenkoordinaten. Beide leer heißt: Sie bleiben, wo sie sind.',
      'parking.z_mm':
        'So tief fährt Z danach, in Maschinenkoordinaten. 0 ist ganz oben, also steht hier eine negative Zahl. Dort soll sie nichts treffen, wenn sie ohne Strom absinkt.',
      'parking.max_tool_mm':
        'So lang darf ein Werkzeug dabei sein, ab der Nase der Spindel gemessen wie in der Werkzeugtabelle. 0 heißt: nur mit leerer Spindel. Ein längeres träfe zuerst auf.',
    },
    modbusNote:
      'Fragt die Steuerung den Umrichter über RS-485 ab, steht das nur im Expertenmodus, unter [spindle.modbus].',
    stepsDialog: {
      title: 'Schritte je Millimeter, Achse {axis}',
      pulses: 'Schritte je Umdrehung, am Antrieb eingestellt',
      pulsesHint: 'Steht meist an den kleinen Schaltern des Antriebs, etwa 1600.',
      ratio: 'Umdrehungen des Motors für eine der Spindel',
      ratioHint: '1, wenn der Motor direkt daran sitzt.',
      pitch: 'Steigung der Spindel (mm)',
      pitchHint: 'So weit fährt die Achse bei einer Umdrehung, etwa 5.',
      result: 'Das sind {steps} Schritte je Millimeter.',
      take: 'Übernehmen',
    },
  },
  /** Seiten, auf denen jemand an der Maschine nachweist, dass das Profil stimmt (ADR-0042). */
  commissioning: {
    title: 'Inbetriebnahme',
    pages: {
      card: 'Karte',
      estop: 'Not-Aus',
      switches: 'Schalter',
      drives: 'Antriebe',
      direction: 'Drehrichtung',
      scale: 'Maßstab',
      homing: 'Referenzfahrt',
      spindle: 'Spindel',
      probes: 'Taster',
    },
    pageState: { open: 'noch offen', done: 'nachgewiesen', absent: 'nicht nötig' },
    progress: '{done} von {all} nachgewiesen',
    runBy: '{by} prüft gerade',
    allDone: 'Alles ist nachgewiesen.',
    unavailable: 'Der Stand der Inbetriebnahme ist gerade nicht zu lesen.',
    practice:
      'Im Simulator ist das zum Üben. Hier hängt nichts daran, und was nur eine echte Karte kennt, fehlt.',
    neededForPower:
      'Solange Karte, Not-Aus und Schalter nicht nachgewiesen sind, lässt sich die Maschine nicht einschalten.',
    neededForPrograms:
      'Einschalten geht schon. Solange noch etwas offen ist, fragt jeder Programmstart nach.',
    who: 'Wer prüft?',
    whoHint: 'Name oder Kürzel. Es steht danach neben jedem Nachweis und im Protokoll.',
    begin: 'Seite beginnen',
    goOn: 'Weiter prüfen',
    nextPage: 'Weiter mit „{page}“',
    again: 'Noch einmal',
    againTitle: '{item} noch einmal prüfen',
    againText:
      'Das bisherige Ergebnis gilt dann sofort nicht mehr, auch wenn die neue Prüfung abgebrochen wird. Davon hängt ab, ob sich die Maschine einschalten lässt und ob die Achsen eine Referenz bekommen.',
    againConfirm: 'Noch einmal prüfen',
    onlyCorrections:
      'Hier fehlt nur noch, was im Profil zu berichtigen ist. Zuerst einen Entwurf mit diesen Werten aktivieren.',
    someoneInside: 'Erst „Prüfen beenden“',
    pause: 'Prüfen beenden',
    skip: 'Übergehen …',
    skipTitle: '{item} übergehen',
    skipText:
      'Was niemand geprüft hat, fällt erst auf, wenn es darauf ankommt. Name und Grund stehen danach im Protokoll.',
    skipReason: 'Warum geht es an dieser Maschine nicht?',
    skipConfirm: 'Übergehen',
    firstOther: 'Zuerst kommt die Seite „{page}“.',
    notReady: 'Die Steuerung ist noch nicht bereit.',
    mustBeOff: 'Dafür muss die Maschine ausgeschaltet sein.',
    mustBeOn: 'Dafür muss die Maschine eingeschaltet sein.',
    terminal: 'Eingang {number}',
    signal: { tripped: 'meldet sich', free: 'frei' },
    estopChain: { open: 'Not-Aus-Kette offen', closed: 'Not-Aus-Kette geschlossen' },
    moved: 'Gefahren: {distance} mm',
    hint: 'Hinweis',
    item: 'Punkt',
    found: 'Ergebnis',
    states: {
      open: 'offen',
      proven: 'nachgewiesen',
      outdated: 'neu nötig',
      skipped: 'übergangen',
      /** Dazu steht ein Wert im Profil, der nicht stimmt. */
      corrected: 'zu berichtigen',
      /** Mit dem berichtigten Profil müsste er ohnehin neu erbracht werden. */
      waiting: 'erst nach der Berichtigung',
    },
    outdatedHint: 'Im Profil stehen andere Werte.',
    byAt: '{by}, {at}',
    corrections: 'Im Profil zu berichtigen',
    correctionsText:
      'Daraus wird ein neuer Entwurf. Das Profil, das gilt, bleibt, wie es ist, bis jemand den Entwurf aktiviert. Danach ist das Berichtigte noch einmal zu prüfen.',
    correctionsLater: 'Ein Entwurf wird daraus erst nach „Prüfen beenden“.',
    correct: 'Entwurf mit diesen Werten',
    discard: 'Verwerfen',
    intro: {
      card: 'Die Steuerung hat die Karte selbst erkannt. Zu prüfen ist noch, was geschieht, wenn ihr Kabel abgeht.',
      estop:
        'Die Maschine bleibt dabei aus. Der Not-Aus schaltet sie über die Hardware ab. Hier zeigt sich, ob die Steuerung ihn auch sieht und einen abgerissenen Draht bemerkt. Ob er den Antrieben wirklich den Strom nimmt, zeigt nur ein Messgerät.',
      switches:
        'Die Maschine bleibt dabei aus. Die Antriebe brauchen aber Strom, sonst melden sie eine Störung. Vorher bei gedrücktem Not-Aus jede Achse von ihren Schaltern wegschieben und ihn dann entriegeln. Jeder Schalter ist einmal von Hand zu betätigen, genau der, der verlangt ist. Danach kommen die Drähte.',
      drives:
        'Die Zahlen neben jedem Antrieb hat der Service ausgerechnet. Ob sie zu diesem Antrieb passen, steht nur in seinem Datenblatt. Danach fließt zum ersten Mal Strom durch die Motoren: Spätestens jetzt mit einem Messgerät prüfen, dass der Not-Aus ihn den Antrieben nimmt.',
      direction:
        'Jede Achse fährt einen kleinen Schritt. Vorher alle Achsen von Hand etwa in die Mitte stellen, die Spindel leer, der Tisch frei. Eine Hand bleibt am Not-Aus.',
      scale:
        'Zuerst 1 mm mit dem Lineal ansehen: Fährt die Achse zehnmal so weit, zerdrückt sie sonst die Messuhr. Dann 2 mm in die Richtung, in der gemessen wird, damit das Spiel heraus ist. Danach die Uhr auf null stellen und die Seite beginnen.',
      homing:
        'Zuerst fährt jede Achse langsam auf ihre Schalter, damit sich zeigt, an welchem Ende jeder sitzt und dass die Maschine dort ausgeht. Danach sucht jede ihre Referenz. Eine Hand bleibt am Not-Aus, und keine ist an der Achse.',
      spindle:
        'Vorher alle Achsen referenzieren und unter „Werkzeuge“ mit „Was steckt?“ sagen, dass die Spindel leer ist. Sie läuft nur wenige Sekunden und geht von selbst wieder aus.',
      probes: 'Die Maschine bleibt dabei aus. Jeder Taster ist einmal anzutippen.',
    },
    items: {
      card: 'Karte antwortet',
      cable: 'Netzwerkkabel',
      estop: 'Not-Aus',
      'switch.*.min': 'Endschalter {axis} minus',
      'switch.*.max': 'Endschalter {axis} plus',
      'switch.*.home': 'Referenzschalter {axis}',
      'switch.probe': 'Taster',
      'switch.toolsetter': 'Messtaster',
      'fault.*': 'Störungsmeldung {axis}',
      'fault.spindle': 'Störungsmeldung der Spindel',
      'wire.*': 'Draht an Eingang {number}',
      'drive.*': 'Antrieb {axis}',
      'rest.*': 'Z ohne Strom',
      'direction.*': 'Drehrichtung {axis}',
      'scale.*': 'Maßstab {axis}',
      'stop.*.min': 'Fahrt auf Endschalter {axis} minus',
      'stop.*.max': 'Fahrt auf Endschalter {axis} plus',
      'stop.*.home': 'Fahrt auf Referenzschalter {axis}',
      'reference.*': 'Referenz {axis}',
      'spindle.cw': 'Spindel rechts herum',
      'spindle.ccw': 'Spindel links herum',
    },
    /** Der Auftrag, groß genug für zwei Schritte Abstand. Darunter, worauf es ankommt. */
    tasks: {
      any: {
        unplug: 'Netzwerkkabel der Karte abziehen',
        trip: '{item}: jetzt betätigen',
        already: '{item} meldet sich schon',
        clear: '{item}: wieder loslassen',
        pull_wire: '{item}: einen Draht abziehen',
        reconnect: 'Den Draht wieder anklemmen',
        pull_wires: 'Nacheinander jeden Draht abziehen und wieder anklemmen',
        compare: '{item}: mit dem Datenblatt vergleichen',
        switch_on: 'Maschine einschalten',
        drive: '{axis} einen Schritt fahren',
        home: 'Referenzfahrt von {axis} starten',
        run: '{item}: kurz laufen lassen',
        answer: '{item}: Was ist zu sehen?',
        measure: '{item}: jetzt ablesen',
        release_estop: 'Not-Aus entriegeln',
        release_estop_detail:
          'Solange er gedrückt ist, fehlt auch den Antrieben der Strom, und dann zählt hier nichts. Gibt es ein Sicherheitsrelais, danach zurücksetzen. Ist längst alles entriegelt, ist der Draht seiner Rückmeldung ab.',
        wait: 'Kurz warten, bis die Antriebe wieder laufen',
        wait_detail: 'So lange nichts betätigen. Es geht von selbst weiter.',
        done: 'Fertig: alle Hände aus der Maschine nehmen',
        done_detail:
          'Dann „Prüfen beenden“ drücken. Bis dahin lässt sich die Maschine nicht einschalten.',
        abandoned: 'Nachsehen, ob noch jemand in die Maschine fasst',
        abandoned_detail:
          'Das Gerät, an dem {by} hier geprüft hat, ist nicht mehr verbunden. Erst wenn niemand mehr hineinfasst, „Prüfen beenden“ drücken. Bis dahin lässt sich die Maschine nicht einschalten.',
      },
      cable: {
        unplug_detail:
          'Am Rechner oder an der Karte. Die Steuerung fällt dabei aus, genau das soll sie. Danach das Kabel wieder anstecken und oben „Steuerung neu starten“ drücken.',
        done: 'Bemerkt: Kabel wieder anstecken',
        done_detail:
          'Danach oben „Steuerung neu starten“ und hier „Prüfen beenden“ drücken, sobald niemand mehr in den Schrank fasst.',
      },
      estop: {
        trip: 'Not-Aus drücken',
        trip_detail: 'Ist er noch gedrückt, zuerst entriegeln und dann neu drücken.',
        clear: 'Not-Aus wieder entriegeln',
        clear_detail: 'Gibt es ein Sicherheitsrelais, danach zurücksetzen.',
        pull_wire: 'Am Not-Aus einen Draht der Rückmeldung abziehen',
        pull_wire_detail:
          'Dort, wo er herkommt: am Hilfskontakt des Not-Aus oder am Sicherheitsrelais, nicht an der Karte. Nur so zeigt sich, dass Eingang {terminal} wirklich zu ihm gehört. Der Not-Aus bleibt dabei entriegelt.',
        reconnect: 'Den Draht wieder anklemmen',
      },
      switch: {
        answer: '{item} ist jetzt frei',
        answer_tripped: '{item} meldet sich wieder',
        trip_detail:
          'Von Hand, an der Maschine. Erwartet wird Eingang {terminal}, und nur er darf sich melden.',
      },
      fault: {
        trip: '{item}: am Antrieb eine Störung auslösen',
        trip_detail:
          'Oft genügt es, seinen Strom abzuschalten. Geht es an diesem Antrieb nicht, übergehen. Erwartet wird Eingang {terminal}.',
        clear: '{item}: die Störung wieder beheben',
        already: '{item} liegt schon an',
        answer: '{item} ist jetzt weg',
        answer_tripped: '{item} liegt wieder an',
      },
      wires: {
        pull_wires_detail:
          'Die Reihenfolge ist gleich. Ein Stecker mit mehreren Drähten erledigt alle auf einmal. Was noch fehlt, steht unten.',
      },
      drive: {
        compare_detail:
          'Puls, Pause und die beiden Zeiten für die Richtung stehen im Datenblatt des Antriebs. Dort dürfen sie höchstens so groß sein wie hier.',
      },
      rest: {
        switch_on_detail:
          'Vorher Z von Hand etwa in die Mitte stellen. Darunter darf nichts liegen.',
        trip: 'Not-Aus drücken',
        trip_detail:
          'Vorher die Höhe von Z anzeichnen. Keine Messuhr darunter stellen: Sinkt Z ganz ab, zerdrückt sie die Uhr. Nur der Not-Aus nimmt jedem Antrieb den Strom.',
        measure: 'Wie weit ist Z gesunken?',
        measure_detail:
          'Den Not-Aus mindestens 30 Sekunden gedrückt lassen. Alles zählt, was zu sehen ist. Ist nichts zu sehen, 0 eintragen. Danach entriegeln.',
      },
      direction: {
        drive_detail:
          'Auf eine der beiden Tasten drücken und dabei auf die Achse sehen, nicht hierher. 1 mm ist gut zu sehen.',
        answer: 'Wohin ist {axis} gerade gefahren?',
        answer_detail: 'Gemeint ist nur der letzte Schritt.',
      },
      scale: {
        drive: '{axis} mindestens 5 mm in derselben Richtung fahren',
        drive_detail:
          'Immer dieselbe Taste, nie zurück, und nach jedem Druck auf die Uhr sehen. Genauer wird es mit 10 mm.',
        measure: 'Was zeigt die Messuhr?',
        measure_detail: 'Ohne Vorzeichen, in Millimetern. Oder einfach weiterfahren.',
      },
      stop: {
        switch_on: '{axis} kurz vor {switch} stellen und einschalten',
        switch_on_detail:
          'Bei gedrücktem Not-Aus von Hand bis etwa 5 mm davor, dann entriegeln und einschalten. Steht sie noch auf einem Endschalter, zuerst „Vom Endschalter wegfahren“. Lässt sie sich nicht bewegen, fährt sie nachher in Schritten hin.',
        drive: 'Mit {key} in Schritten auf {switch} fahren',
        drive_detail:
          'Er muss sich melden, und die Maschine muss von selbst ausgehen. Geschieht das nicht, sofort Not-Aus. Ist sie noch weit weg, bei gedrücktem Not-Aus von Hand näher heran.',
        answer: 'Ist {axis} gerade so gefahren?',
      },
      stopHome: {
        switch_on: '{axis} kurz vor {switch} stellen und einschalten',
        switch_on_detail:
          'Bei gedrücktem Not-Aus von Hand bis etwa 5 mm davor, von der Mitte her, denn von hinten meldet er sich auch. Dann entriegeln und einschalten. Steht sie noch auf einem Endschalter, zuerst „Vom Endschalter wegfahren“. Lässt sie sich nicht bewegen, fährt sie nachher in Schritten hin.',
        drive: 'Mit {key} in Schritten auf {switch} fahren',
        drive_detail:
          'In dieser Richtung sucht ihn die Achse nachher von selbst. Er muss sich melden, bevor sie einen Endschalter oder den Anschlag erreicht. Die Maschine bleibt dabei an.',
        answer: 'Ist {axis} gerade so gefahren?',
      },
      reference: {
        home_detail: 'Sie sucht ihren Schalter, fährt ein Stück zurück und bleibt stehen.',
      },
      /** Diese Achse hat keinen Referenzschalter. */
      mark: {
        home: 'Referenz von {axis} setzen',
        home_detail: 'Sie fährt dabei nicht. Vorher von Hand genau an ihre Marke stellen.',
      },
      spindle: {
        answer: 'Wie herum ist sie gelaufen?',
        answer_detail:
          'Von oben auf die Spindel gesehen: rechts herum ist im Uhrzeigersinn, so schneidet ein üblicher Fräser.',
      },
    },
    /**
     * Welches Ende gemeint ist. Ein fahrender Tisch steht dort, wo das Werkzeug nicht ist.
     *
     * SAFETY: Wer hier den falschen betätigt, hat die Endschalter vertauscht.
     */
    ends: {
      x: {
        min: 'Gemeint ist das Ende, an dem das Werkzeug ganz links über dem Tisch steht. Fährt der Tisch, steht er dann ganz rechts.',
        max: 'Gemeint ist das Ende, an dem das Werkzeug ganz rechts über dem Tisch steht. Fährt der Tisch, steht er dann ganz links.',
      },
      y: {
        min: 'Gemeint ist das Ende, an dem das Werkzeug ganz vorn über dem Tisch steht. Fährt der Tisch, steht er dann ganz hinten.',
        max: 'Gemeint ist das Ende, an dem das Werkzeug ganz hinten über dem Tisch steht. Fährt der Tisch, steht er dann ganz vorn.',
      },
      z: {
        min: 'Gemeint ist das Ende, an dem die Spindel ganz unten steht. Fährt der Tisch, steht er dann ganz oben.',
        max: 'Gemeint ist das Ende, an dem die Spindel ganz oben steht. Fährt der Tisch, steht er dann ganz unten.',
      },
    },
    /** Hat sich eine andere Klemme gemeldet als die verlangte. */
    otherTerminal: 'Gemeldet hat sich stattdessen Eingang {number}.',
    isThisSwitch: 'Das war {item}: Eingang {number} ins Profil',
    isThisWire: 'Das war der Draht am Not-Aus: Eingang {number} ins Profil',
    /** SAFETY: Genau das, was gerade ist. Wer nur zu früh gedrückt hat, darf ihm nicht zustimmen. */
    isInverted: {
      switch: {
        free: 'Jemand betätigt ihn gerade: umgekehrt ins Profil',
        tripped: 'Niemand betätigt ihn gerade: umgekehrt ins Profil',
      },
      fault: {
        free: 'Der Antrieb hat gerade eine Störung: umgekehrt ins Profil',
        tripped: 'Der Antrieb läuft gerade ohne Störung: umgekehrt ins Profil',
      },
    },
    beginAgain: 'Noch einmal beginnen',
    compared: 'Stimmt mit dem Datenblatt überein',
    yesAsShown: 'Ja, wie der Pfeil',
    noReversed: 'Nein, andersherum',
    asShown: 'Wie der Pfeil',
    reversed: 'Andersherum',
    didNotMove: 'Gar nicht',
    /** Was Plus heißt, je Achse. Der Tisch fährt immer entgegengesetzt zum Werkzeug. */
    wayOf: {
      x: {
        plus: 'Das Werkzeug wandert über dem Teil nach rechts. Fährt der Tisch, geht er nach links.',
        minus:
          'Das Werkzeug wandert über dem Teil nach links. Fährt der Tisch, geht er nach rechts.',
      },
      y: {
        plus: 'Das Werkzeug wandert über dem Teil nach hinten. Fährt der Tisch, kommt er nach vorn.',
        minus:
          'Das Werkzeug wandert über dem Teil nach vorn. Fährt der Tisch, geht er nach hinten.',
      },
      z: {
        plus: 'Die Spindel geht nach oben. Fährt der Tisch, geht er nach unten.',
        minus: 'Die Spindel geht nach unten. Fährt der Tisch, geht er nach oben.',
      },
    },
    measured: 'Gemessen (mm)',
    take: 'Übernehmen',
    rightWay: 'Richtig herum',
    wrongWay: 'Falsch herum',
    didNotTurn: 'Gar nicht',
    speed: 'Drehzahl (U/min)',
    runNow: 'Laufen lassen',
    cannotRun: 'Geht erst, wenn alle Achsen referenziert sind und die Spindel steht.',
    needsSpeed: 'Zuerst eine Drehzahl eingeben, für den Anfang eine kleine.',
    fixedSpeed:
      'Die Steuerung kann sie nur ein- und ausschalten. Sie läuft sofort mit {rpm} U/min. Abstand halten.',
  },
  execute: {
    title: 'Ausführen',
    preview: 'Bahnvorschau',
    previewCanvas: 'Interaktive 3D-Bahnvorschau',
    legend: 'Farben der Vorschau',
    noProgram: 'Kein Programm geladen',
    previewLoading: 'Vorschau wird geladen …',
    previewUnavailable: 'Für das geladene Programm ist noch keine Vorschau verfügbar.',
    previewError: 'Vorschau konnte nicht erstellt werden',
    previewErrorLine: 'Zeile {line}: {message}',
    previewWithoutWebGl:
      'Dieser Browser kann die Bahn nicht zeichnen, ihm fehlt WebGL. Prüfen und Starten gehen trotzdem.',
    blocks: 'Sätze',
    line: 'Satz',
    progress: 'Fortschritt',
    remaining: 'Restzeit',
    remainingPaused: 'Restzeit, hält',
    state: 'Stand',
    choose: 'Programm wählen',
    reload: 'Neu laden',
    start: 'Start',
    pause: 'Pause',
    resume: 'Fortsetzen',
    resuming: 'Geht weiter …',
    singleBlock: 'Einzelsatz',
    dryRun: 'Probelauf',
    currentPath: 'aktiv',
    completedPath: 'gefahren',
    remainingPath: 'offen',
    rapidPath: 'Eilgang',
  },
  source: {
    changed: 'Original geändert. Gefahren wird die geladene Fassung von {moment}.',
    deleted: 'Original gelöscht. Gefahren wird die geladene Fassung von {moment}.',
  },
  start: {
    title: 'Programm starten',
    titleOf: '{program} starten',
    dryRunTitle: 'Probelauf',
    dryRunTitleOf: 'Probelauf von {program}',
    dryRunText:
      'Z fährt ganz nach oben und bleibt dort gesperrt. X und Y fahren wie im Programm. Spindel und Kühlmittel bleiben aus. Gewechselt wird nichts, es fährt das Werkzeug, das jetzt steckt.',
    dryRunDanger:
      'X und Y fahren wirklich. Was bis zu diesem Werkzeug hinaufreicht, wird getroffen. Nach oben muss es jetzt frei sein.',
    /** Wie das Werkzeug zum Programm kommt. */
    approach: 'Anfahren',
    approaches: { normal: 'Von hier aus', safe_approach: 'Sicher anfahren' },
    approachText: {
      normal: 'Das Programm beginnt dort, wo das Werkzeug jetzt steht.',
      safe_approach:
        'Nach oben muss das Werkzeug jetzt frei sein. Zuerst fährt Z ganz nach oben, dann fahren X und Y über den ersten Schnitt{place}. Erst dort beginnt das Programm.',
    },
    approachPlace: ' bei X {x}, Y {y}',
    checking:
      'Das Programm wird geprüft. Bei sehr großen Programmen dauert das bis zu 20 Sekunden …',
    checkAgain: 'Neu prüfen',
    confirm: {
      normal: 'Programm starten',
      z_locked: 'Probelauf starten',
      safe_approach: 'Anfahren und starten',
    },
    endedEarly:
      'Der letzte Lauf endete vorzeitig, das Teil ist nicht fertig. Ein neuer Start beginnt wieder mit der ersten Zeile.',
    blocked: 'Start gesperrt',
    otherParts: 'Steht hier noch ein früheres Teil?',
    otherPartsHint:
      'In jedem Bereich nachsehen und ankreuzen, wo noch eines steht, auch wenn dieses Programm daran weiterarbeitet. Die anderen vergisst der Service, und dort warnt er danach nicht mehr.',
    stillThere: 'Hier steht noch eines: Maschine X {x}, Y {y}',
    between: '{from} bis {to}',
    lastMilled: 'auf dem Tisch {side}, zuletzt „{program}“ in {wcs}',
    lastZeroed: 'auf dem Tisch {side}, zuletzt in {wcs} genullt',
    across: 'von {from} bis {to}',
    inTheMiddle: 'in der Mitte',
    mayBeOwn:
      'Dort fräst auch dieses Programm. Den Haken nur wegnehmen, wenn dort außer einem neuen Teil nichts mehr steht.',
    allGone: 'Hier steht keines mehr',
    othersGone: 'In den anderen steht keines mehr',
    toConfirm: 'Vor dem Start bestätigen',
    notes: 'Hinweise',
    nothingFound: 'Die Bahn liegt im Verfahrweg, alle Werkzeuge stehen in der Tabelle.',
    findingInLine: 'Zeile {line}: {message}',
    ranges: 'Fahrbereich in Maschinenkoordinaten',
    axis: 'Achse',
    program: 'Programm fährt',
    allowed: 'Erlaubt',
    range: '{from} bis {to} mm',
    rangeHeld: 'im Probelauf gesperrt',
    origin: 'Nullpunkt',
    originAt: '{wcs} bei X {x}, Y {y}, Z {z}',
    originChanged: 'zuletzt geändert {moment}, {cause}',
    originUnchanged: 'keine Änderung im Verlauf',
    originRotated: 'um {angle}° gedreht',
    tools: 'Werkzeuge',
    tool: 'T{tool} ({length} mm lang)',
    missingTool: 'T{tool} (nicht in der Tabelle)',
    noTools: 'ohne Werkzeugnummer',
    toolChanges: 'Werkzeugwechsel',
    toolChangeCount: '{count}-mal, das Programm wartet dann',
    duration: 'Dauer',
    durationWithoutChanges: '{duration} ohne die Werkzeugwechsel',
    nothingMoves: 'Das Programm bewegt nichts.',
    unclear:
      'Auf den Start kam keine Antwort. Vielleicht läuft das Programm schon. Ohne Verbindung hält es nur Not-Aus an.',
  },
  tools: {
    title: 'Werkzeugtabelle',
    empty: 'Keine Werkzeuge in der Werkzeugtabelle.',
    inSpindle: 'in der Spindel',
    create: 'Werkzeug anlegen',
    edit: 'Bearbeiten',
    delete: 'Löschen',
    number: 'Nummer',
    pocket: 'Tasche',
    type: 'Art',
    length: 'Länge (mm)',
    diameter: 'Durchmesser (mm)',
    columns: { length: 'Länge', diameter: 'Durchmesser' },
    unit: 'Maße in mm',
    comment: 'Kommentar',
    save: 'Werkzeug speichern',
    createTitle: 'Werkzeug anlegen',
    editTitle: 'Werkzeug bearbeiten',
    deleteTitle: 'Werkzeug löschen',
    deleteText: 'Soll Werkzeug T{tool} endgültig gelöscht werden?',
    deleteConfirm: 'Werkzeug löschen',
    /** Was von einem Werkzeug steckt, sagt die Steuerung. Beide stehen klein in der Tabelle. */
    lastInSpindle: 'zuletzt gesteckt',
    counts: 'gilt: {value}',
    deviates: 'LinuxCNC rechnet bei {tools} mit anderen Maßen als diese Tabelle.',
    compare: 'Vergleichen',
    deviationsTitle: 'Welche Maße gelten?',
    deviationsText:
      'Ein Programm hat Werkzeuge vermessen, oder jemand hat G10 L1 eingegeben. Seither rechnet LinuxCNC anders als die Tabelle. Bis das entschieden ist, lässt sich an ihr nichts ändern.',
    deviationsZero:
      'Ist Z seither mit einem dieser Werkzeuge genullt, passt es zu den Maßen von LinuxCNC. Wer die der Tabelle nimmt, setzt Z danach neu.',
    inTable: 'Tabelle',
    inForce: 'LinuxCNC',
    notInTable: 'steht nicht darin',
    measures: 'Länge {length}, Durchmesser {diameter}',
    sideDropped:
      'Ein Werkzeug hat in LinuxCNC auch einen Versatz zur Seite. Den kennt die Tabelle nicht, danach gilt er nicht mehr.',
    takeOver: 'Maße von LinuxCNC',
    keepTable: 'Maße der Tabelle',
    whatIsInKey: 'Was steckt?',
    whatIsIn: 'Was steckt in der Spindel?',
    believed: 'Laut Steuerung steckt T{tool}.',
    believedEmpty: 'Laut Steuerung ist die Spindel leer.',
    changeAborted: 'Der letzte Werkzeugwechsel wurde aber abgebrochen.',
    neverTold: 'Seit dem Start der Steuerung hat das noch niemand gesagt.',
    toldBefore:
      'Seit dem Start der Steuerung hat das noch niemand gesagt. Zuletzt steckte T{tool}.',
    lookedUp: 'Nachgesehen, es steckt',
    spindleEmpty: 'nichts',
    otherTool: 'Ein anderes? Zuerst in der Tabelle antippen.',
    tell: 'So ist es',
    heightKey: 'Bezugshöhe',
    heightTitle: 'Bezugshöhe merken',
    touches: 'Berührt T{tool} jetzt den festen Punkt?',
    touchesEmpty: 'Berührt die leere Spindel jetzt den festen Punkt?',
    tellFirst: 'Zuerst unter „Was steckt?“ angeben, was in der Spindel steckt.',
    heightText:
      'Ein fester Punkt ist einer, den jedes Werkzeug berühren kann, etwa ein Endmaß auf dem Tisch. Berührt ihn danach ein anderes Werkzeug, rechnet die Steuerung dessen Länge aus.',
    heightNow: 'Bisher gemerkt: {reference}.',
    noHeight:
      'Zurzeit ist keine Bezugshöhe gemerkt. Sie verfällt, wenn jemand Z neu von Hand referenziert oder im Profil eine Achse ändert.',
    heightMoved: 'Z ist inzwischen verfahren. Bitte nachsehen, ob es den Punkt noch berührt.',
    withEmpty: '{moment}, mit der leeren Spindel',
    withTool: '{moment}, mit T{tool}',
    rememberHeight: 'Höhe merken',
    touchOff: 'Länge aus Z-Position',
    touchOffHint: 'Das Werkzeug berührt dazu denselben Punkt wie beim Merken der Bezugshöhe.',
    touchOffDone: '{length} mm, gerechnet gegen die Bezugshöhe von {reference}.',
    touchOffLocked: 'Gerade nicht aus der Z-Position zu nehmen: {reason}',
    notNow: 'Die Maschine muss eingeschaltet, referenziert und in Ruhe sein.',
    numberTaken: 'T{tool} gibt es schon.',
    pocketTaken: 'In Tasche {pocket} steckt schon T{tool}.',
    measure: 'Werkzeug messen',
    invalid: 'Bitte alle Werkzeugwerte gültig eingeben.',
    loadError: 'Werkzeugtabelle konnte nicht geladen werden.',
    updateError: 'Werkzeugtabelle konnte nicht aktualisiert werden.',
    short: '{type} {diameter} mm',
    types: {
      end_mill: 'Schaftfräser',
      drill: 'Bohrer',
      face_mill: 'Planfräser',
      probe: 'Taster',
      other: 'Sonstige',
    },
  },
  toolChange: {
    title: 'Werkzeugwechsel',
    insert: 'T{tool} einsetzen',
    instruction: 'Bitte Werkzeug T{tool} einsetzen.',
    emptySpindle: 'Bitte die Spindel leeren.',
    noTool: 'leer',
    tool: '{type}, {diameter} mm Durchmesser',
    spindleAtRest: 'Die Spindel steht.',
    spindleTurning: 'Die Spindel dreht noch. Nicht hineingreifen.',
    spindleUnknown: 'Ob die Spindel steht, ist nicht bekannt. Vor dem Hineingreifen nachsehen.',
    goesOn: 'Nach dem Bestätigen laufen Spindel und Achsen sofort an.',
    confirmed: 'Bestätigt. Hände weg!',
    previous: 'T{tool} ist bestätigt. Das ist schon der nächste Wechsel.',
    previousEmpty: 'Die leere Spindel ist bestätigt. Das ist schon der nächste Wechsel.',
    inserted: 'T{tool} ist eingesetzt',
    empty: 'Spindel ist leer',
    abort: 'Abbrechen: „Stopp“ oben rechts.',
  },
  diagnostics: {
    title: 'Diagnose',
    version: 'Version',
    io: 'Endschalter und Signale',
    axis: 'Achse',
    switches: { min: 'Minimum', max: 'Maximum', home: 'Referenz' },
    drive: 'Antrieb {axis}',
    free: 'frei',
    triggered: 'ausgelöst',
    /** In der Tabelle ist nur für ein kurzes Wort Platz. */
    noSwitch: 'keiner',
    notConnected: 'nicht angeschlossen',
    fine: 'in Ordnung',
    faulty: 'gestört',
    spindleDrive: 'Spindelantrieb',
    atSpeed: 'Drehzahl erreicht',
    yes: 'ja',
    no: 'nein',
    probe: 'Taster',
    toolsetter: 'Messtaster',
    unproven: '{state}, noch nicht geprüft',
    estop: 'Not-Aus',
    spindleEnable: 'Spindelfreigabe',
    links: 'Verbindungen',
    service: 'Machine-Service',
    linuxcnc: 'LinuxCNC',
    hostmot2: 'HostMot2 / Mesa',
    modbus: 'Modbus-RTU',
    network: 'Zusehen im Netz',
    networkState: { closed: 'aus', failed: 'gestört' },
    networkUnknown: 'nicht lesbar',
    notReady: 'Keine gültigen Werte, solange die Steuerung nicht bereit ist.',
    unreadable: 'Gerade nicht lesbar.',
    terminals: 'Eingangsklemmen der Karte',
    terminal: 'Eingang {number}',
    terminalFree: 'frei',
    terminalCurrent: 'Strom',
    terminalNoCurrent: 'kein Strom',
    terminalUses: {
      'x-min': 'Endschalter X minus',
      'x-max': 'Endschalter X plus',
      'x-home': 'Referenz X',
      'x-fault': 'Störung X',
      'y-min': 'Endschalter Y minus',
      'y-max': 'Endschalter Y plus',
      'y-home': 'Referenz Y',
      'y-fault': 'Störung Y',
      'z-min': 'Endschalter Z minus',
      'z-max': 'Endschalter Z plus',
      'z-home': 'Referenz Z',
      'z-fault': 'Störung Z',
      estop: 'Not-Aus',
      'at-speed': 'Drehzahl erreicht',
      'spindle-fault': 'Störung Spindel',
      probe: 'Taster',
      toolsetter: 'Messtaster',
    },
    release: 'Freigabekette',
    releaseParts: {
      granted: { label: 'Achsen und Spindel', good: 'freigegeben', bad: 'gesperrt' },
      heartbeat: { label: 'Lebenszeichen', good: 'kommt an', bad: 'fehlt' },
      estop_chain: { label: 'Not-Aus-Kette', good: 'geschlossen', bad: 'offen' },
      card: { label: 'Mesa-Karte', good: 'in Ordnung', bad: 'gestört' },
      drives: { label: 'Antriebe', good: 'in Ordnung', bad: 'gestört' },
    },
    notMonitored: 'wird nicht überwacht',
    linkState: {
      starting: 'wird gestartet',
      failed: 'ausgefallen',
      connected: 'verbunden',
      disconnected: 'unterbrochen',
      error: 'Fehler',
      sim: 'Simulation',
      not_configured: 'nicht konfiguriert',
    },
    log: 'Protokoll',
    logOlder: 'Älterer Monat',
    logNewer: 'Neuerer Monat',
    logRefresh: 'Aktualisieren',
    logSave: 'Protokoll speichern',
    logDetails: 'Einzelheiten',
    logError: 'Protokoll nicht lesbar: {message}',
    noLog: 'Keine Einträge in diesem Monat',
    spindle: 'Spindel und Umrichter',
    current: 'Motorstrom',
    temperature: 'Umrichtertemperatur',
    driveFault: 'Umrichterfehler',
    noFault: 'keiner',
    stale: 'Messwerte veraltet',
  },
  program: {
    title: 'Programm',
    files: 'Programme',
    code: 'G-Code',
    empty: 'Keine Programme vorhanden.',
    noSelection: 'Programm aus der Liste auswählen.',
    upload: 'Programm hochladen',
    uploadError: 'Speichern fehlgeschlagen: {message}',
    edit: 'Bearbeiten',
    save: 'Speichern',
    saveAs: 'Speichern unter',
    saveName: 'Dateiname',
    saveFirst: 'erst speichern',
    check: 'Prüfen',
    checkValid: 'Keine Interpreterfehler gefunden.',
    firstCut: 'Zum ersten Mal schneidet es in Zeile {line}, bei X {x} und Y {y} mm ({wcs}).',
    noCut: 'Mit den Nullpunkten, die jetzt gelten, schneidet es nirgends.',
    showLine: 'Zeile {line} zeigen',
    checkError: 'Prüfung fehlgeschlagen: {message}',
    errorLine: 'Fehler in Zeile {line}: {message}',
    inLine: 'Zeile {line}: {message}',
    unsaved: '{name}, nicht gespeichert',
    discard: 'Verwerfen',
    discardTitle: 'Änderungen verwerfen',
    discardText: 'Die Änderungen an „{name}“ sind nicht gespeichert und gehen verloren.',
    discardConfirm: 'Änderungen verwerfen',
    editingLoaded:
      'Dieses Programm ist geladen. Änderungen gelten erst, wenn es neu geladen ist, auch während es läuft.',
    showsLoaded: 'Zu sehen ist die geladene Fassung. Speichern legt das Programm wieder an.',
    finishEditing: 'Zum Auswählen oder Laden den Entwurf erst speichern oder verwerfen.',
    tooLarge:
      'Dieses Programm ist zu groß zum Bearbeiten an der Maschine, mehr als {lines} Zeilen oder 1 MiB. Bitte am Rechner ändern und neu hochladen.',
    overwriteTitle: 'Programm überschreiben',
    overwriteConfirm: 'Überschreiben',
    changedMeanwhile:
      '„{name}“ wurde geändert, seit das Bearbeiten begann. Beim Überschreiben gehen diese Änderungen verloren.',
    nameTaken: '„{name}“ gibt es schon. Beim Überschreiben geht es verloren.',
    nameRefused:
      '„{name}“ geht hier nicht als Name. Erlaubt sind Buchstaben ohne Umlaute, Ziffern, Punkt, Strich und Unterstrich.',
    storedAs: 'Gespeichert wird es als „{name}“.',
    notStored: 'Nicht gespeichert: „{name}“. {message}',
    notDeleted: 'Nicht gelöscht: „{name}“. {message}',
    changedThere: 'Es wurde inzwischen geändert.',
    takenThere:
      'Unter diesem Namen gibt es schon etwas anderes. Bitte unter „Programm“ noch einmal versuchen und dann entscheiden.',
    searchAndReplace: 'Suchen und ersetzen',
    search: 'Suchen',
    findNext: 'Weitersuchen',
    replace: 'Ersetzen durch',
    replaceAll: 'Alle ersetzen',
    listError: 'Programmliste konnte nicht geladen werden: {message}',
    readError: 'Programm konnte nicht geladen werden: {message}',
    delete: 'Löschen',
    deleteTitle: 'Programm löschen',
    deleteText: 'Soll das Programm „{name}“ endgültig gelöscht werden?',
    deleteChanged:
      '„{name}“ wurde geändert, seit es auf diesem Bildschirm steht. Beim Löschen gehen auch diese Änderungen verloren.',
    deleteConfirm: 'Programm löschen',
    deleteError: 'Löschen fehlgeschlagen: {message}',
    load: 'In Maschine laden',
    loadError: 'Programm konnte nicht geladen werden.',
    mdi: 'MDI',
    mdiLabel: 'MDI-Zeile',
    mdiPlaceholder: 'G-Code-Zeile eingeben, Pfeil hoch zeigt frühere',
    mdiUnclear:
      'Auf diese Zeile kam keine Antwort. Vielleicht ist sie schon ausgeführt. Erst die Istwerte ansehen.',
    mdiExecute: 'Zeile ausführen',
    modes: 'Aktive G-Funktionen',
    inches: 'G20: Alle Maße zählen in Zoll.',
    relative: 'G91: Alle Wege zählen ab der jetzigen Position.',
  },
  commandReasons: {
    estop_active: 'Not-Aus ist aktiv.',
    not_enabled: 'Die Maschine ist nicht eingeschaltet.',
    not_homed: 'Nicht alle Achsen sind referenziert.',
    wrong_mode: 'Das Kommando ist im aktuellen Modus nicht zulässig.',
    busy: 'Die Maschine ist beschäftigt.',
    limit_violation: 'Die angeforderte Bewegung überschreitet eine Maschinenbegrenzung.',
    invalid_params: 'Die Kommando-Parameter sind ungültig.',
    not_found: 'Das Kommando ist nicht verfügbar.',
    not_available: 'Diese Funktion ist in dieser Version gesperrt.',
    control_starting: 'Die Steuerung startet noch.',
    control_failed:
      'Die Steuerung ist ausgefallen, das Kommando hat die Maschine nicht erreicht. Bewegt sich noch etwas, Not-Aus drücken.',
    internal_error: 'Das Kommando konnte nicht ausgeführt werden.',
    program_not_loaded: 'Es ist kein Programm geladen.',
    jog_ended: 'Der Jog ist schon beendet. Zum Weiterfahren neu drücken.',
    wrong_tool: 'LinuxCNC wartet auf ein anderes Werkzeug.',
    table_outdated:
      'Die Werkzeugtabelle hat sich inzwischen geändert. Bitte noch einmal ansehen und dann ändern.',
    text_outdated: 'Dort steht inzwischen ein anderer Text. Bitte ansehen und dann entscheiden.',
    not_executed: 'LinuxCNC hat das Kommando nicht ausgeführt.',
    wrong_program_state: 'Das Programm ist nicht im erforderlichen Zustand.',
    check_outdated: 'Seit der Startprüfung hat sich etwas geändert. Bitte neu prüfen.',
    start_blocked: 'Die Startprüfung hat den Start gesperrt.',
    confirmation_required: 'Ein Befund der Startprüfung ist noch nicht bestätigt.',
    forbidden: 'Diese Verbindung darf nicht bedienen.',
    profile_invalid: 'Das Profil ist nicht gültig.',
    unknown: 'Das Kommando wurde abgelehnt.',
  },
  localErrors: {
    connectionLost: 'Die Verbindung zum Machine-Service wurde unterbrochen.',
    invalidServiceResponse: 'Der Machine-Service hat eine ungültige Antwort geliefert.',
    unanswered:
      'Der Machine-Service antwortet nicht. Vielleicht holt er es noch nach. Bitte warten und dann nachsehen.',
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

/** Wodurch sich ein Nullpunkt geändert hat. */
export function causeText({ detail, kind }: { detail: string | null; kind: CauseKind }): string {
  return interpolate(de.origins.causes[kind], { detail: detail ?? '' });
}

type CauseKind = keyof typeof de.origins.causes;

/**
 * Nennt, warum etwas abgelehnt ist. Den genauen Grund und was stattdessen geht, weiß nur der Service.
 *
 * SAFETY: A list of the reasons that come with a sentence of their own lacked one, and a speed that
 * MDI refuses read „Diese Funktion ist in dieser Version gesperrt“ (B-286). Only once the control has
 * failed our own comes first: Behind a long cause „Not-Aus drücken“ would be cut off.
 */
export function rejectionText({ reason, message }: RejectedCommandResponse): string {
  return message && reason !== 'control_failed' ? message : commandReasonText(reason);
}

/** Überschrift einer Meldung: ihr eigener Name oder, wie schwer sie wiegt. */
export function eventTitle({ name, sender, severity }: ApiEvent): string {
  const title = de.eventName[name as keyof typeof de.eventName] ?? de.severity[severity];
  return sender === 'linuxcnc' ? interpolate(de.event.fromLinuxCnc, { title }) : title;
}
