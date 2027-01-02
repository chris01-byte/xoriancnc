/**
 * Baut absichtlich Fehler in die Oberfläche ein: Bemerken die Tests sie?
 *
 * Grüne Tests beweisen nur etwas, wenn sie bei einem Fehler rot werden. Je Durchlauf ändert dieses
 * Werkzeug genau eine Stelle, und zwar nur im Speicher. Für den Service macht das
 * `tools/mutation_check.py`.
 *
 *     npm run test:faults
 *     npm run test:faults -- --only Halten,state/theme
 *     npm run test:faults -- --part 1/3
 */
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { availableParallelism } from 'node:os';
import { basename, resolve } from 'node:path';
import { parseArgs } from 'node:util';

import { createCompiler } from './compiler.ts';
import { damaged, type Damage } from './damage.ts';
import { faults, type Fault } from './faults.ts';

const root = resolve(import.meta.dirname, '..');
const vitest = resolve(root, 'node_modules/vitest/vitest.mjs');
const objectionTo = createCompiler(root);
/** Alle Tests nacheinander brauchen auf einem langsamen Kern der CI rund fünf Minuten. */
const patienceMs = 900_000;

/** Daran ist zu erkennen, dass ein Test nichts bemerkt hat, sondern nur die Seite zerbrach. */
const proveNothing = /ReferenceError|SyntaxError|TypeError|Test timed out/;

interface TestResult {
  failureMessages: string[];
  fullName: string;
  status: string;
}
interface Report {
  success: boolean;
  testResults: { assertionResults: TestResult[]; message: string; name: string }[];
}
interface RedTest {
  /** Die Testdatei, so wie die Fehlerliste sie nennt. */
  file: string;
  name: string;
}

/** Schon eine Testdatei ließ sich nicht laden. Dann hat kein Test etwas bemerkt. */
class NotLoadedError extends Error {}

/** Nenne den ersten roten Test. `null` heißt: Kein Test hat etwas bemerkt. */
async function firstRedTest(
  damage: Damage | null,
  tests: readonly string[],
): Promise<RedTest | null> {
  const files = tests.map((name) => `tests/${name}.test.`);
  const options = ['--config', 'fault-check/vitest.config.ts', '--reporter=json', '--bail=1'];
  // Ohne `npx`, das kostet jedes Mal eine halbe Sekunde.
  const child = spawn(process.execPath, [vitest, 'run', ...options, ...files], {
    cwd: root,
    env: { ...process.env, XORIAN_FAULT: JSON.stringify(damage) },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let isLate = false;
  const clock = setTimeout(() => {
    isLate = true;
    child.kill();
  }, patienceMs);
  const output: Buffer[] = [];
  const complaints: Buffer[] = [];
  child.stdout.on('data', (part: Buffer) => output.push(part));
  child.stderr.on('data', (part: Buffer) => complaints.push(part));
  const code = await new Promise<number | null>((done) => child.on('close', done));
  clearTimeout(clock);
  // Am Exit-Code ist es nicht zu sehen: Auch wer abgebrochen wird, nennt einen.
  if (isLate) throw new Error(`Tests finden in ${patienceMs / 1000} s kein Ende`);
  if (code === null) throw new Error('Die Tests hat jemand abgebrochen');
  if (code === 0) return null;
  const text = Buffer.concat(output).toString();
  const report = JSON.parse(text.slice(text.indexOf('{'))) as Report;
  const all = report.testResults.flatMap(({ assertionResults, name }) =>
    assertionResults.map((test) => ({ ...test, file: basename(name).split('.')[0]! })),
  );
  const red = all.find(({ status }) => status === 'failed');
  if (red === undefined) {
    // Der nachgebildete Browser beschwert sich bei jedem Lauf, dass er nicht zeichnen kann.
    const lines = Buffer.concat(complaints).toString().split('\n');
    const reasons = [...report.testResults.map(({ message }) => message), ...lines].filter(
      (line) => line !== '' && !line.startsWith('Not implemented:'),
    );
    throw new NotLoadedError(`Tests lassen sich nicht laden: ${reasons.join('\n').slice(0, 2000)}`);
  }
  const [reason = ''] = red.failureMessages;
  if (proveNothing.test(reason)) {
    throw new Error(`„${red.fullName}“ ist rot, aber nur wegen: ${reason.split('\n')[0]}`);
  }
  return { file: red.file, name: red.fullName };
}

/** Baue einen Fehler ein. Meist bemerken ihn schon die Tests, die für die Datei zuständig sind. */
async function judge({ tests, ...damage }: Fault): Promise<string | null> {
  const text = damaged(readFileSync(resolve(root, 'src', damage.file), 'utf8'), damage);
  const objection = objectionTo(damage, text);
  if (objection !== null) throw new Error(`zerbricht nur die Seite: ${objection}`);
  const red = (await firstRedTest(damage, tests)) ?? (await firstRedTest(damage, []));
  if (red === null) return null;
  // Unter Last wird mancher Test auch ohne Grund rot, aber kaum zweimal derselbe.
  const again = await firstRedTest(damage, [red.file]);
  if (again?.name !== red.name) {
    const second = again === null ? 'keiner' : `„${again.name}“`;
    throw new Error(`„${red.name}“ ist nur manchmal rot, beim zweiten Mal war es ${second}`);
  }
  return red.name;
}

/** Lies „2/3“ als „jeder dritte Fehler ab dem zweiten“. */
function shareOf(part: string): (_fault: Fault, index: number) => boolean {
  const [, number, total] = /^([1-9]\d*)\/([1-9]\d*)$/.exec(part)?.map(Number) ?? [];
  if (number === undefined || total === undefined || number > total) {
    throw new Error(`„${part}“ ist kein Teil wie 2/3`);
  }
  return (_fault, index) => index % total === number - 1;
}

async function main(): Promise<number> {
  const { values } = parseArgs({
    options: {
      jobs: { type: 'string', default: String(availableParallelism()) },
      only: { type: 'string', default: '' },
      part: { type: 'string', default: '1/1' },
    },
  });
  const wanted = values.only.toLowerCase().split(',');
  const chosen = faults
    .filter(({ file, name }) => {
      const text = `${file} ${name}`.toLowerCase();
      return wanted.some((part) => text.includes(part));
    })
    .filter(shareOf(values.part));
  if (chosen.length === 0) throw new Error(`Kein Fehler enthält „${values.only}“`);
  const jobs = Number(values.jobs);
  if (!Number.isInteger(jobs) || jobs < 1) throw new Error(`Läufe zugleich: „${values.jobs}“?`);

  // Der Gegenlauf. Wären die Tests schon ohne Fehler rot, gälte jeder als bemerkt.
  // Auf einem vollen Rechner startet manchmal ein Teil davon nicht. Dann läuft alles noch einmal.
  const before = await firstRedTest(null, []).catch((error: unknown) => {
    if (!(error instanceof NotLoadedError)) throw error;
    console.error(`${error.message}\nNoch einmal:`);
    return firstRedTest(null, []);
  });
  if (before !== null) {
    throw new Error(`Tests sind schon ohne absichtlichen Fehler rot: ${before.name}`);
  }

  let noticed = 0;
  const problems: string[] = [];
  const queue = chosen.values();
  const work = async () => {
    for (const fault of queue) {
      const name = `${fault.name}  (${fault.file})`;
      const begun = performance.now();
      const tell = (verdict: string, test = '') => {
        const seconds = ((performance.now() - begun) / 1000).toFixed(0).padStart(3);
        console.log(`${verdict.padEnd(11)} ${seconds} s  ${name}  ${test}`);
      };
      try {
        const test = await judge(fault);
        tell(test === null ? 'UNBEMERKT' : 'bemerkt', test === null ? '' : `[${test}]`);
        if (test === null) problems.push(`${name}: kein Test bemerkt den Fehler`);
        else noticed += 1;
      } catch (error) {
        tell('UNBRAUCHBAR');
        problems.push(`${name}: ${error instanceof Error ? error.message : String(error)}`);
      }
    }
  };
  await Promise.all(Array.from({ length: jobs }, work));
  console.log(`\nBemerkt: ${noticed} von ${chosen.length} Fehlern`);
  if (problems.length > 0) console.error(`\nZu klären:\n- ${problems.join('\n- ')}`);
  return noticed === chosen.length ? 0 : 1;
}

process.exitCode = await main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : error);
  return 2;
});
