import type { Damage } from './damage.ts';
import { configurationFaults } from './faults/configuration.ts';
import { connectionFaults } from './faults/connection.ts';
import { dialogFaults } from './faults/dialogs.ts';
import { draftFaults } from './faults/drafts.ts';
import { dryRunFaults } from './faults/dry-run.ts';
import { frameFaults } from './faults/frame.ts';
import { holdFaults } from './faults/holding.ts';
import { probingFaults } from './faults/probing.ts';
import { stopFaults } from './faults/stopping.ts';
import { storageFaults } from './faults/storage.ts';
import { viewFaults } from './faults/views.ts';

export interface Fault extends Damage {
  name: string;
  /** Testdateien, die ihn am ehesten bemerken. Erst danach laufen alle. */
  tests: readonly string[];
}

/** Die Fehler einer Datei: was dann falsch läuft, und welche Stelle wie anders lautet. */
export interface FaultyFile {
  file: string;
  tests: readonly string[];
  faults: readonly (readonly [name: string, before: string, after: string])[];
}

export const faults: readonly Fault[] = [
  ...connectionFaults,
  ...stopFaults,
  ...holdFaults,
  ...dialogFaults,
  ...probingFaults,
  ...frameFaults,
  ...dryRunFaults,
  ...viewFaults,
  ...draftFaults,
  ...configurationFaults,
  ...storageFaults,
].flatMap(({ faults: entries, file, tests }) =>
  entries.map(([name, before, after]) => ({ name, file, tests, before, after })),
);
