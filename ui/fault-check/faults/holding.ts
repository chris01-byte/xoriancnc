import type { FaultyFile } from '../faults.ts';

/** Alles, was nur wirkt, solange es jemand hält. */
export const holdFaults: readonly FaultyFile[] = [
  {
    file: 'components/hold-button.tsx',
    tests: ['hold-button'],
    faults: [
      ['Halten: eine halbe Sekunde genügt', 'const holdMs = 1000;', 'const holdMs = 500;'],
      [
        'Halten: eine hängende Seite zählt mit',
        'Math.min(now - before, longestTickMs)',
        'now - before',
      ],
      [
        'Halten: ein gesperrter Knopf nimmt den Druck an',
        "    else if (disabled) setHint('early');\n",
        '',
      ],
      [
        'Halten: neben einem Ärmel auf dem Bildschirm',
        '!event.isPrimary || areSeveralPressing()',
        'false',
      ],
      [
        'Halten: Handballen liegt schon auf, neuer Finger zählt',
        '!event.isPrimary || areSeveralPressing()',
        'areSeveralPressing()',
      ],
      [
        'Halten: Maus gedrückt, Finger zählt trotzdem',
        '!event.isPrimary || areSeveralPressing()',
        '!event.isPrimary',
      ],
      [
        'Halten: weiterer Finger stört nicht',
        "  listen('pointerdown', () => {\n    end();\n    onOther();\n  });\n",
        '',
      ],
      [
        'Halten: weiterer Finger bricht ab, aber niemand sagt es',
        '    end();\n    onOther();\n',
        '    end();\n',
      ],
      ['Halten: mit der rechten Maustaste', '    if (event.button !== 0) return;\n', ''],
      [
        'Halten: Finger rutscht hinunter und zurück',
        '(event.buttons & primaryButton) === 0 || !isOnButton()',
        '(event.buttons & primaryButton) === 0',
      ],
      [
        'Halten: Knopf rutscht unter dem Finger weg',
        '    if (!isOnButton()) {\n      end();\n    } else if (held',
        '    if (held',
      ],
      [
        'Halten: losgelassen, während eine andere Maustaste drückt',
        '(event.buttons & primaryButton) === 0 || !isOnButton()',
        '!isOnButton()',
      ],
      [
        'Halten: Bewegung eines anderen Zeigers zählt',
        '    if (event.pointerId !== pointerId) return;\n',
        '',
      ],
      ['Halten: Fenster nicht mehr vorn', '    if (!(target instanceof Element)) end();\n', ''],
      [
        'Halten: Fokus wandert mit der Maus auf den Knopf',
        '    if (!(target instanceof Element)) end();\n',
        '    end();\n',
      ],
      ['Halten: Seite verlassen', "  listen('pagehide', end);\n", ''],
      [
        'Halten: Seite nicht mehr zu sehen',
        "    if (document.visibilityState === 'hidden') end();\n",
        '',
      ],
      [
        'Halten: Menü offen',
        "    if (pointerType !== 'touch' && pointerType !== 'pen') end();\n",
        '',
      ],
      [
        'Halten: langes Halten bricht sich selbst ab',
        "    if (pointerType !== 'touch' && pointerType !== 'pen') end();\n",
        '    end();\n',
      ],
      [
        'Halten: langes Halten mit dem Stift bricht sich selbst ab',
        "pointerType !== 'touch' && pointerType !== 'pen'",
        "pointerType !== 'touch'",
      ],
      [
        'Halten: Browser öffnet beim Halten sein Menü',
        '(event) => event.preventDefault()',
        '() => undefined',
      ],
      ['Halten: Loslassen zählt nicht', "'pointerup', ", ''],
      ['Halten: vom Browser abgebrochener Finger zählt weiter', "'pointercancel', ", ''],
      ['Halten: verlorener Zeiger zählt weiter', ", 'lostpointercapture'", ''],
      [
        'Halten: Sperre beendet den Druck nicht',
        '  useLayoutEffect(() => () => letGo.current(), [disabled]);\n',
        '',
      ],
      [
        'Halten: wirkt mehrmals',
        '    } else {\n      end();\n      onHeld();',
        '    } else {\n      onHeld();',
      ],
      ['Halten: hört nach dem Ende weiter zu', '    listening.abort();\n', ''],
      ['Halten: Fortschritt nicht zu sehen', 'width: `${(heldMs / holdMs) * 100}%`', "width: '0%'"],
      ['Halten: Fortschritt bleibt stehen', '    onProgress(0);\n', ''],
      ['Halten: keiner sagt, dass zu halten ist', '{underway ?? de.hold[hint]}', '{underway}'],
      ['Halten: der Hinweis bleibt beim nächsten Versuch stehen', "      setHint('long');\n", ''],
      [
        'Halten: zu früh gedrückt, niemand sagt es',
        "    else if (disabled) setHint('early');\n",
        '    else if (disabled) return;\n',
      ],
      [
        'Halten: wirkt schon beim Klick',
        '      onPointerDown={press}\n',
        '      onClick={onHeld}\n      onPointerDown={press}\n',
      ],
      [
        'Halten: Browser hält den Finger nicht fest, die Uhr läuft trotzdem',
        '  } catch {\n    return () => undefined;\n  }\n',
        '  } catch {\n    // weiter\n  }\n',
      ],
      [
        'Halten: das Loslassen draußen bleibt unbemerkt',
        'button.setPointerCapture(pointerId);',
        'void pointerId;',
      ],
      [
        'Halten: nennt bei zwei Fingern den falschen Grund',
        "    if (!event.isPrimary || areSeveralPressing()) setHint('alone');\n    else if (disabled) setHint('early');",
        "    if (disabled) setHint('early');\n    else if (!event.isPrimary || areSeveralPressing()) setHint('alone');",
      ],
      ['Halten: Esc beendet es nicht', '    if (isEscape(event)) end();\n', ''],
    ],
  },
  {
    file: 'features/setup/use-continuous-jog.ts',
    tests: ['continuous-jog', 'setup-view'],
    faults: [
      [
        'Die Taste ist inzwischen eine andere: Loslassen hält nicht an',
        '    for (const name of endings) window.addEventListener(name, letGo, true);\n',
        '',
      ],
      [
        'Losgelassen, während eine andere Maustaste drückt: fährt weiter',
        "'pointercancel', 'pointermove'] as const",
        "'pointercancel'] as const",
      ],
      ['Vom Browser abgebrochener Finger fährt weiter', "'pointercancel', ", ''],
      [
        'Jede Bewegung beim Halten hält an',
        " || (type === 'pointermove' && (buttons & primaryButton) !== 0)",
        '',
      ],
      ['Nach dem Loslassen erneuert die Oberfläche weiter', '      clearInterval(timer);\n', ''],
      [
        'Niemand erneuert den Jog',
        "setInterval(() => send('jog.renew', { axis }), renewalIntervalMs)",
        'setInterval(() => undefined, renewalIntervalMs)',
      ],
      [
        'Die Erneuerung kommt zu selten',
        'const renewalIntervalMs = 150;',
        'const renewalIntervalMs = 400;',
      ],
      [
        'Die Oberfläche erneuert weiter, obwohl der Totmann angehalten hat',
        '              release(axis);\n',
        '',
      ],
      [
        'Ein abgelehnter Jog wird weiter erneuert',
        '            } else {\n              stop(axis);\n            }',
        '            }',
      ],
      [
        'Fährt weiter, wenn das Fenster den Fokus verliert',
        "    window.addEventListener('blur', stopAll);\n",
        '',
      ],
      [
        'Fährt weiter, wenn jemand die Seite verlässt',
        "    window.addEventListener('pagehide', stopAll);\n",
        '',
      ],
      [
        'Fährt weiter, wenn die Seite nicht mehr zu sehen ist',
        "      if (document.visibilityState === 'hidden') {\n        stopAll();\n      }",
        '',
      ],
      [
        'Ein offenes Menü verschluckt das Loslassen',
        "    window.addEventListener('contextmenu', stopBeforeMenu, true);\n",
        '',
      ],
      [
        'Fährt weiter, wenn jemand die Ansicht wechselt',
        '      // SAFETY: Component teardown must not leave a browser-owned jog renewal alive.\n      stopAll();\n',
        '',
      ],
      [
        'Auch die rechte Maustaste fährt',
        '        if (event.button !== 0) {\n          return;\n        }\n',
        '',
      ],
      [
        'Ein zweiter Druck startet eine fahrende Achse neu',
        '      if (activeJogs.current.has(axis)) {\n        return;\n      }\n\n',
        '',
      ],
    ],
  },
  {
    file: 'features/setup/use-key-jog.ts',
    tests: ['setup-view'],
    faults: [
      ['Bild auf fährt Z nach unten', "PageUp: ['z', 'plus']", "PageUp: ['z', 'minus']"],
      ['Bild ab fährt Z nach oben', "PageDown: ['z', 'minus']", "PageDown: ['z', 'plus']"],
      ['Pfeil links fährt X plus', "ArrowLeft: ['x', 'minus']", "ArrowLeft: ['x', 'plus']"],
      ['Pfeil hoch fährt Y minus', "ArrowUp: ['y', 'plus']", "ArrowUp: ['y', 'minus']"],
      ['Fahrtasten rollen zugleich die Seite', '        event.preventDefault();\n', ''],
      [
        'Tasten: Ein Finger daneben schaltet nicht ab',
        "['pointerdown', 'touchstart', 'wheel']",
        "['touchstart', 'wheel']",
      ],
      [
        'Tasten: Ein weiterer Finger daneben schaltet nicht ab',
        "['pointerdown', 'touchstart', 'wheel']",
        "['pointerdown', 'wheel']",
      ],
      [
        'Tasten: Das Mausrad schaltet nicht ab',
        "['pointerdown', 'touchstart', 'wheel']",
        "['pointerdown', 'touchstart']",
      ],
      [
        'Tasten: Das Mausrad über dem Schalter schaltet nicht ab',
        "type === 'wheel' || !isHere",
        '!isHere',
      ],
      ['Tasten: Der Schalter schaltet sich selbst ab', "type === 'wheel' || !isHere", 'true'],
      [
        'Tasten fahren, obwohl der Schalter nicht zu sehen ist',
        '!event.repeat && !isInSight(event.currentTarget)',
        'false',
      ],
      [
        'Tasten fahren auch mit Strg',
        'event.ctrlKey || event.altKey || event.metaKey || event.shiftKey',
        'event.altKey || event.metaKey || event.shiftKey',
      ],
      [
        'Tasten fahren auch mit Alt',
        'event.ctrlKey || event.altKey || event.metaKey || event.shiftKey',
        'event.ctrlKey || event.metaKey || event.shiftKey',
      ],
      [
        'Tasten fahren auch mit der Befehlstaste',
        'event.ctrlKey || event.altKey || event.metaKey || event.shiftKey',
        'event.ctrlKey || event.altKey || event.shiftKey',
      ],
      [
        'Tasten fahren auch mit Umschalt',
        'event.ctrlKey || event.altKey || event.metaKey || event.shiftKey',
        'event.ctrlKey || event.altKey || event.metaKey',
      ],
      [
        'Befehlstaste: Die Achse fährt weiter',
        "    window.addEventListener('keydown', releaseAll, true);\n",
        '',
      ],
      [
        'Tasten fahren immer',
        '!isOn || binding === undefined || isForBrowser',
        'binding === undefined || isForBrowser',
      ],
      [
        'Tasten fahren auch, wenn etwas anderes bedient wird',
        '      onBlur: () => setIsOn(false),\n',
        '      onBlur: () => undefined,\n',
      ],
      [
        'Tasten bleiben für immer eingeschaltet',
        'setTimeout(() => setIsOn(false), unusedMs)',
        'setTimeout(() => undefined, unusedMs)',
      ],
      [
        'Tasten schalten sich mitten im Fahren ab',
        '        setUses((count) => count + 1);\n        if (event.repeat',
        '        if (event.repeat',
      ],
      ['Loslassen der Taste hält nicht an', '      onRelease(axis);\n', ''],
      [
        'Umbenannte Taste hält nicht an',
        'held.current.set(event.code, axis);',
        'held.current.set(event.key, axis);',
      ],
      [
        'Nach einer Unterbrechung fahren die Tasten weiter',
        '  if (isOn && !isReady) setIsOn(false);\n',
        '',
      ],
      ['Tasten fahren, obwohl es gesperrt ist', 'event.repeat || !canMove', 'event.repeat'],
      ['Gehaltene Taste beginnt immer neu', 'event.repeat || !canMove', '!canMove'],
      [
        'Nach dem Einschalten hat der Schalter keinen Fokus',
        '        event.currentTarget.focus(); // Nicht jeder Browser gibt ihn beim Klicken.\n',
        '',
      ],
    ],
  },
  {
    file: 'features/setup/jog-pad.tsx',
    tests: ['setup-view'],
    faults: [
      [
        'Die Taste einer fahrenden Achse wird gesperrt',
        '!jog?.isActive(axis) && (speed === null || !canMove(axis))',
        'speed === null || !canMove(axis)',
      ],
      [
        'Ohne Grenzen aus dem Profil sieht die Taste bedienbar aus',
        '(speed === null || !canMove(axis))',
        '!canMove(axis)',
      ],
      [
        'Die Tasten fahren, obwohl es gesperrt ist',
        '(speed === null || !canMove(axis))',
        'speed === null',
      ],
      [
        'Die Taste sagt nicht, wie weit ein Druck fährt',
        '<small>{stepText(step)}</small>',
        '<small />',
      ],
    ],
  },
  {
    file: 'features/setup/jog-choices.ts',
    tests: ['setup-view'],
    faults: [['Die gewählte Geschwindigkeit wirkt nicht', '(maximum * speed) / 100', 'maximum']],
  },
  {
    file: 'features/setup/use-jog-choice.ts',
    tests: ['setup-view'],
    faults: [
      ['Nach dem Einschalten gilt die Geschwindigkeit von davor', '    setSpeed(slowest);\n', ''],
      [
        'Jog beginnt mit der höchsten Geschwindigkeit',
        'const slowest = jogSpeeds[0]!;',
        'const slowest = jogSpeeds[2]!;',
      ],
      ['Jog beginnt „Dauernd“', 'useState<JogStep>(0.1)', 'useState<JogStep>(null)'],
    ],
  },
  {
    file: 'components/override-slider.tsx',
    tests: ['override-slider'],
    faults: [
      [
        'Regler: Antippen verstellt ihn',
        '      if (Math.max(aside, along) < slipPx) return;\n',
        '',
      ],
      [
        'Regler: springt beim Anfassen',
        '      current.x += Math.sign(clientX - current.x) * slipPx;\n',
        '',
      ],
      [
        'Regler: folgt der rechten Maustaste',
        'event.button !== 0 || !event.isPrimary',
        '!event.isPrimary',
      ],
      [
        'Regler: folgt einem weiteren Finger',
        'event.button !== 0 || !event.isPrimary',
        'event.button !== 0',
      ],
      [
        'Regler: gesperrt und trotzdem zu fassen',
        '!event.isPrimary || isLocked',
        '!event.isPrimary || value === null',
      ],
      ['Regler: folgt auch fremden Fingern', ' || current.pointerId !== pointerId', ''],
      [
        'Regler: Loslassen außerhalb des Fensters zählt nicht',
        '    if ((buttons & primaryButton) === 0) return letGo();\n',
        '',
      ],
      ['Regler: folgt weiter, während die Seite rollt', '          onPointerCancel={giveUp}\n', ''],
      [
        'Regler: folgt weiter, wenn er den Finger verloren hat',
        '          onLostPointerCapture={letGo}\n',
        '',
      ],
      ['Regler: folgt nach dem Loslassen weiter', '          onPointerUp={letGo}\n', ''],
      [
        'Regler: läuft über sein Ende hinaus',
        'Math.min(maximum, Math.max(minimum, Math.round(current.from + moved)))',
        'Math.round(current.from + moved)',
      ],
      [
        'Regler: läuft unter sein Ende',
        'Math.max(minimum, Math.round(current.from + moved))',
        'Math.max(0, Math.round(current.from + moved))',
      ],
      ['Regler: folgt mit einer unteren Grenze zu schnell', '* (maximum - minimum);', '* maximum;'],
      [
        'Regler: der Griff steht mit einer unteren Grenze falsch',
        "'--part': Math.max(0, (shown ?? minimum) - minimum) / (maximum - minimum),",
        "'--part': (shown ?? 0) / maximum,",
      ],
      [
        'Regler: eine Taste springt ans Ende',
        '          if (farKeys.has(event.key)) event.preventDefault();\n',
        '          void event;\n',
      ],
      ['Regler: zeigt beim Ziehen nicht, wohin', '    setWanted(next);\n', ''],
      ['Regler: steht nach dem Loslassen, wo er hingezogen war', '    setWanted(null);\n', ''],
      [
        'Ein Regler ohne bekannte Stellung lässt sich bewegen',
        'disabled={isLocked}',
        'disabled={disabled}',
      ],
      ['Ein gesperrter Regler nimmt Tasten an', 'disabled={isLocked}', 'disabled={value === null}'],
      ['Regler: ein schräges Wischen verstellt ihn', 'const sideways = 2;', 'const sideways = 0;'],
      [
        'Regler: der Griff steht nach einem Abriss, wo er gezogen war',
        '  if (isLocked && wanted !== null) setWanted(null);\n',
        '',
      ],
      [
        'Regler: wer beim Abriss zog, verstellt ihn danach weiter',
        '    if (isLocked) drag.current = null;\n',
        '',
      ],
      [
        'Regler: ein Wischen lässt den Vorschub erhöht zurück',
        '    if (isRaised && value !== null && value >= current.from) onChange(current.from);\n',
        '    void isRaised;\n',
      ],
      [
        'Regler: ein Wischen nimmt ein Verlangsamen zurück',
        'current.sent > current.from',
        'current.sent !== current.from',
      ],
      [
        'Regler: ein Wischen hebt auf, dass ein anderes Gerät gebremst hat',
        ' && value !== null && value >= current.from',
        '',
      ],
      [
        'Regler: ein Wischen geht nur zurück, wenn der Status schon nachgekommen ist',
        'value >= current.from',
        'value > current.from',
      ],
    ],
  },
];
