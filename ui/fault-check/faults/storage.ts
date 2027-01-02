import type { FaultyFile } from '../faults.ts';

/** Sicherung, USB-Sticks und die Seite nach einem Update (ADR-0033). */
export const storageFaults: readonly FaultyFile[] = [
  {
    file: 'state/websocket-client.ts',
    tests: ['websocket-client'],
    faults: [
      [
        'Welche Version läuft, erfährt die Seite nicht',
        "      this.store.showRelease(response.release ?? '');\n",
        '',
      ],
    ],
  },
  {
    file: 'state/machine-screen.ts',
    tests: ['stick-dialog'],
    faults: [
      [
        'Am Rechner der Maschine liegt die Dateiauswahl des Browsers über „Stopp“',
        "agent.split(' ').includes('XorianScreen')",
        "agent === 'XorianScreen'",
      ],
      [
        'Ein fremdes Gerät fragt nach einem Stick im Rechner der Maschine',
        "agent.split(' ').includes('XorianScreen')",
        "agent.includes('XorianScreen')",
      ],
    ],
  },
  {
    file: 'state/release.ts',
    tests: ['release'],
    faults: [
      [
        'Nach einem Update bleibt ein Tablet bei der alten Seite',
        '    reload();\n',
        '    void reload;\n',
      ],
      [
        'Ein Neuladen nimmt jemandem „Stopp“ weg, während einer unterwegs ist',
        "connection === 'online' && !isStopUnderway && stopNotice === null",
        "connection === 'online'",
      ],
      ['Ein Stopp, der nicht ankam, geht beim Neuladen unter', ' && stopNotice === null', ''],
      [
        'Die Seite lädt sich ohne Ende neu',
        '    if (sessionStorage.getItem(reloadedForKey) === release) return;\n',
        '',
      ],
      [
        'Beim Entwickeln lädt sich die Seite nach jeder Anmeldung neu',
        'if (!mayReload || !own || release === null',
        'if (!mayReload || release === null',
      ],
    ],
  },
  {
    file: 'features/files/stick-dialog.tsx',
    tests: ['stick-dialog'],
    faults: [
      [
        'Ein Programm vom Stick heißt wie eine Sicherung',
        "path.toLowerCase().endsWith(backupSuffix) === (kind === 'backup')",
        "path.toLowerCase().endsWith(backupSuffix) || kind === 'program'",
      ],
      [
        'Ein später eingesteckter Stick erscheint nie',
        'if (!controller.signal.aborted) timer = window.setTimeout(() => void look(), looksEveryMs);',
        'void looksEveryMs;',
      ],
      [
        'Ein geschlossener Dialog fragt den Stick weiter',
        '      controller.abort();\n      window.clearTimeout(timer);\n',
        '',
      ],
      [
        'Woran das Lesen vom Stick scheitert, steht nirgends',
        '      onFile(await api.readFromStick(stick.id, file.path));\n    } catch (cause) {\n      setProblem(messageFrom(cause));\n',
        '      onFile(await api.readFromStick(stick.id, file.path));\n    } catch {\n',
      ],
      ['Nach einem gescheiterten Lesen ist die Liste gesperrt', '      setIsReading(false);\n', ''],
      [
        'Dass auf dem Stick mehr liegt, steht nicht da',
        '            {stick.is_complete ? null : <p className="hint">{de.sticks.tooMany}</p>}\n',
        '',
      ],
      [
        'Der Dialog schließt, während der Stick noch beschrieben wird',
        "onCancel={step === 'writing' ? undefined : onClose}",
        'onCancel={onClose}',
      ],
      [
        'Der Stick gilt als fertig, bevor alles darauf steht',
        '      await api.writeToStick(stick.id, file);\n',
        '      void api.writeToStick(stick.id, file);\n',
      ],
      [
        'Auf einen schreibgeschützten Stick lässt sich drücken',
        ' || !stick.is_writable || stick.free_bytes < file.size}',
        ' || stick.free_bytes < file.size}',
      ],
      ['Auf einen vollen Stick lässt sich drücken', ' || stick.free_bytes < file.size}', '}'],
      [
        'Ein gescheitertes Schreiben sieht aus wie ein Ende',
        "      setProblem(messageFrom(cause));\n      setStep('choosing');\n",
        "      setStep('done');\n",
      ],
    ],
  },
  {
    file: 'features/backup/backup-page.tsx',
    tests: ['backup-page'],
    faults: [
      [
        'Eine Sicherung gilt sofort, ohne dass jemand sieht, was sich ändert',
        'void ask(async () => setPlan(await api.check(file)));',
        'void ask(async () => setKeptAs(await api.restore((await api.check(file)).plan_id)));',
      ],
      [
        'Dass die Sicherung von einer anderen Maschine stammt, steht nicht da',
        '{plan.is_this_machine ? null : (',
        '{true ? null : (',
      ],
      [
        'Dass danach ein anderes Profil gilt, steht nicht da',
        '{after === before ? null : (',
        '{true ? null : (',
      ],
      [
        'Was danach fehlt, steht nicht da',
        "const kinds = ['new', 'changed', 'gone'] as const;",
        "const kinds = ['new', 'changed'] as const;",
      ],
      [
        'Zwölf Namen sehen aus wie alle',
        '  return count > 0 ? interpolate(de.backup.more, { count, names: text }) : text;\n',
        '  void count;\n  return text;\n',
      ],
      [
        'Dass andere HAL-Zeilen nicht zurückkommen, steht nicht da',
        '      {plan.has_other_hal_lines ? <p>{de.backup.halLines}</p> : null}\n',
        '',
      ],
      [
        'Wo der Stand von eben liegt, erfährt niemand',
        'setKeptAs(await api.restore(plan.plan_id))',
        'void (await api.restore(plan.plan_id))',
      ],
      [
        'Zwei Zurückspielen zugleich',
        '<TouchButton disabled={isBusy} onClick={() => picker.current?.open()}>',
        '<TouchButton onClick={() => picker.current?.open()}>',
      ],
    ],
  },
  {
    file: 'api/storage-api.ts',
    tests: ['storage-api'],
    faults: [
      [
        'Ein unverständlicher Plan wird gezeigt',
        'isPlan(document) ? document : null',
        'document as unknown as RestorePlan',
      ],
      [
        'Ein Name mit Prozentzeichen findet auf dem Stick nichts',
        "path.split('/').map(encodeURIComponent).join('/')",
        'path',
      ],
      [
        'Sicherung und Sticks brauchen keine Anmeldung mehr',
        "headers: token ? { 'X-Xorian-Access': token } : undefined,",
        'headers: undefined,',
      ],
      [
        'Warum der Service etwas ablehnt, steht nicht da',
        '(await errorMessage(response)) ?? de.localErrors.invalidServiceResponse',
        'de.localErrors.invalidServiceResponse',
      ],
    ],
  },
  {
    file: 'views/configuration-view.tsx',
    tests: ['configuration-view'],
    faults: [
      [
        'Ohne offenen Entwurf gibt es keine Sicherung',
        "!['list', 'commissioning', 'backup'].includes(page)",
        "!['list', 'commissioning'].includes(page)",
      ],
      [
        'Eine gescheiterte Sicherung bleibt unerwähnt',
        '<BackupPage api={storage} ask={ask} isBusy={isBusy} />',
        '<BackupPage api={storage} ask={(work) => work().catch(() => undefined)} isBusy={isBusy} />',
      ],
    ],
  },
  {
    file: 'views/diagnostics-view.tsx',
    tests: ['diagnostics-view'],
    faults: [
      [
        'Ohne Verbindung steht in der Diagnose keine Version, sondern nichts',
        '{release ?? de.connection[connection]}',
        '{release}',
      ],
    ],
  },
];
