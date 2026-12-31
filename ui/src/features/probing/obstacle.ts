import type { ProbingKind, StatusData } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';
import { isAllowed } from '../../state/action-availability';

export type Feeler = 'probe' | 'toolsetter';

/** Sagt, wer bei diesem Ablauf auslöst: der Taster in der Spindel oder der auf dem Tisch. */
export function feelerOf(kind: ProbingKind): Feeler {
  return kind === 'tool_length' || kind === 'calibrate_toolsetter' ? 'toolsetter' : 'probe';
}

/**
 * Nennt, warum dieser Ablauf gerade nicht beginnen kann, `null`, wenn nichts dagegen spricht.
 *
 * Das ist nur Komfort. Verbindlich prüfen es Service und Maschinenprozess (ADR-0031).
 */
export function whyNot(status: StatusData | null, kind: ProbingKind): string | null {
  const { why } = de.probing;
  const probing = status?.probing;
  if (status === null || probing === undefined) return why.unknown;
  const name = feelerOf(kind);
  const feeler = probing[name];
  if (feeler === null) return name === 'probe' ? why.noProbe : why.noToolsetter;
  if (!isAllowed(status, 'probe.apply')) return why.notNow;
  const wrongTool = whyNotThisTool(status, kind);
  if (wrongTool !== null) return wrongTool;
  // SAFETY: Whether she still runs down is asked last, and only as far as somebody measures it.
  if (status.spindle === undefined) return why.notNow;
  if (status.spindle.direction !== 'stopped') return why.spindleOn;
  if (status.spindle.at_rest === false) return why.spindleTurning;
  if (feeler.tripped === null) return why.unknown;
  if (status.position === undefined) return why.noPosition;
  if (feeler.tripped) return why.tripped[name];
  if (kind === 'tool_length' && probing.toolsetter?.reference == null) return why.notSetUp;
  if (kind === 'calibrate_length' && status.length_reference == null) return why.noHeight;
  return null;
}

/** Nennt, wer gerade gegen etwas drückt, sodass nur noch langsam gejoggt wird. */
export function touching(status: StatusData | null): Feeler | null {
  const probing = status?.probing;
  // Ohne diese Grenze hängt er im Schrank, oder am Messtaster ist nur ein Kabel ab.
  if (probing === undefined || probing.jog_limit_mm_min === null) return null;
  if (probing.probe?.tripped === true) return 'probe';
  return probing.toolsetter?.tripped === true ? 'toolsetter' : null;
}

/** SAFETY: Every contact is calculated with the measures of the tool that is really in. */
function whyNotThisTool({ probing, tool }: StatusData, kind: ProbingKind): string | null {
  const { why } = de.probing;
  if (tool === undefined || !tool.confirmed || tool.doubtful_numbers.length > 0) {
    return why.tellFirst;
  }
  const { number } = tool;
  const probe = probing?.probe?.tool;
  if (feelerOf(kind) === 'toolsetter') {
    if (number === 0) return why.needsTool;
    return number === probe ? interpolate(why.isTheProbe, { tool: number }) : null;
  }
  if (number === probe) return null;
  return number === 0
    ? interpolate(why.needsProbeEmpty, { tool: probe ?? '' })
    : interpolate(why.needsProbe, { number, tool: probe ?? '' });
}
