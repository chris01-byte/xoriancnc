import type { ProfileValue } from './profile-api';
import { commissioningPages, isRecord, isTextOrNull, type CommissioningPage } from './protocol';

/** Ein Punkt der Inbetriebnahme (`commissioning.schema.json`). */
export interface ProofEntry {
  /** Etwa `switch.x.min`. */
  id: string;
  page: CommissioningPage;
  /** `outdated`: Das Profil nennt inzwischen andere Werte. `skipped`: Jemand hat ihn übergangen. */
  state: 'open' | 'proven' | 'outdated' | 'skipped';
  can_skip: boolean;
  /** Eingänge, um die es geht. */
  terminals: number[];
  /** Was dazu im Profil steht. */
  about: string | null;
  /** Was gesehen oder gemessen wurde, oder warum jemand ihn übergangen hat. */
  result: string | null;
  by: string | null;
  at: string | null;
}

/** Was im Profil anders heißen muss. Erst ein neuer Entwurf und seine Aktivierung ändern etwas. */
export interface Correction {
  proof: string;
  path: string;
  value: ProfileValue;
  before: ProfileValue | null;
  text: string;
}

/** Antwort auf `commissioning.get`. */
export interface CommissioningDocument {
  revision: number;
  machine: string;
  proofs: ProofEntry[];
  corrections: Correction[];
}

/** Prüft die Antwort auf `commissioning.get`. */
export function isCommissioningDocument(value: unknown): value is CommissioningDocument {
  return (
    isRecord(value) &&
    typeof value.revision === 'number' &&
    typeof value.machine === 'string' &&
    Array.isArray(value.proofs) &&
    value.proofs.every(isProofEntry) &&
    Array.isArray(value.corrections) &&
    value.corrections.every(isCorrection)
  );
}

function isProofEntry(value: unknown): value is ProofEntry {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    commissioningPages.some((page) => page === value.page) &&
    ['open', 'proven', 'outdated', 'skipped'].includes(String(value.state)) &&
    typeof value.can_skip === 'boolean' &&
    Array.isArray(value.terminals) &&
    value.terminals.every((terminal) => typeof terminal === 'number') &&
    [value.about, value.result, value.by, value.at].every(isTextOrNull)
  );
}

function isCorrection(value: unknown): value is Correction {
  return (
    isRecord(value) &&
    typeof value.proof === 'string' &&
    typeof value.path === 'string' &&
    ['number', 'boolean', 'string'].includes(typeof value.value) &&
    typeof value.text === 'string'
  );
}
