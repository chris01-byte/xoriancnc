import type { MachineView } from '../state/machine-view';
import { MachineSymbol } from './symbols';

/** Sagt groß, was die Maschine tut: mit Farbe, Zeichen und Wort (ADR-0035). */
export function StateField({ view: { detail, kind, title, tone } }: { view: MachineView }) {
  return (
    <div className="state-field" data-tone={tone} role="status">
      <MachineSymbol kind={kind} />
      <div>
        <strong>{title}</strong>
        <span>{detail}</span>
      </div>
    </div>
  );
}
