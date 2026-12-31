import type { ToolEntry, ToolMeasures, ToolTable } from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { DialogNote } from '../../components/dialog-note';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';
import { useSettled } from '../../state/press-guard';

interface DeviationsDialogProps {
  /** Das letzte Speichern ist noch unterwegs. */
  isSaving: boolean;
  onCancel: () => void;
  onSave: (tools: ToolEntry[]) => void;
  /** Warum das letzte Speichern nicht ging. */
  problem: string | null;
  table: ToolTable;
}

/**
 * Zeigt, womit LinuxCNC anders rechnet als die Tabelle, und lässt entscheiden, was gilt.
 *
 * SAFETY: After `G10 L1` in a program the table went on showing the old length. Whoever set the next
 * tool by it was wrong by the difference.
 */
export function DeviationsDialog({
  isSaving,
  onCancel,
  onSave,
  problem,
  table,
}: DeviationsDialogProps) {
  const { deviations, tools } = table;
  const isSettled = useSettled(table.checksum) && !isSaving;
  const hasSide = deviations.some(({ x_mm, y_mm }) => x_mm !== 0 || y_mm !== 0);
  return (
    <Dialog onCancel={onCancel} title={de.tools.deviationsTitle}>
      <p>{de.tools.deviationsText}</p>
      <table className="ranges">
        <thead>
          <tr>
            <th scope="col">{de.tools.number}</th>
            <th scope="col">{de.tools.inTable}</th>
            <th scope="col">{de.tools.inForce}</th>
          </tr>
        </thead>
        <tbody>
          {deviations.map((measures) => (
            <tr key={measures.tool}>
              <th scope="row">T{measures.tool}</th>
              <td>{measuresText(tools.find(({ tool }) => tool === measures.tool))}</td>
              <td>{measuresText(measures)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>{de.tools.deviationsZero}</p>
      {hasSide ? (
        <p className="note" data-tone="caution">
          {de.tools.sideDropped}
        </p>
      ) : null}
      {problem === null ? null : <DialogNote tone="danger">{problem}</DialogNote>}
      <div className="dialog__actions">
        <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
        <TouchButton disabled={!isSettled} onClick={() => onSave(tools)}>
          {de.tools.keepTable}
        </TouchButton>
        <TouchButton
          disabled={!isSettled}
          onClick={() => onSave(withMeasures(tools, deviations))}
          tone="primary"
        >
          {de.tools.takeOver}
        </TouchButton>
      </div>
    </Dialog>
  );
}

function measuresText(measures: Pick<ToolMeasures, 'length_mm' | 'diameter_mm'> | undefined) {
  if (measures === undefined) return de.tools.notInTable;
  return interpolate(de.tools.measures, {
    length: formatMillimetres(measures.length_mm),
    diameter: formatMillimetres(measures.diameter_mm),
  });
}

/** Schreibe in die Tabelle, womit LinuxCNC rechnet. Ein Werkzeug, das sie nicht kennt, bleibt weg. */
function withMeasures(tools: readonly ToolEntry[], found: readonly ToolMeasures[]): ToolEntry[] {
  return tools.map((entry) => {
    const measures = found.find(({ tool }) => tool === entry.tool);
    if (measures === undefined) return entry;
    return { ...entry, length_mm: measures.length_mm, diameter_mm: measures.diameter_mm };
  });
}
