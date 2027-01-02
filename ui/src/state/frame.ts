import { createContext, useContext, useId, useLayoutEffect } from 'react';

/** Plätze im festen Rahmen, die eine Ansicht füllt, obwohl sie außerhalb von ihr liegen (ADR-0035). */
export interface Frame {
  /** Unter der Kopfzeile und über allem anderen: Dialoge. */
  layer: HTMLElement | null;
  /** Die senkrechte Tastenreihe. */
  softkeys: HTMLElement | null;
  /** Die offenen Dialoge. Nur der letzte lässt sich bedienen, und solange es einen gibt, sonst nichts. */
  dialogs: readonly string[];
  /** Meldet einen Dialog an. Zurück kommt, was ihn wieder abmeldet. */
  open: (dialog: string) => () => void;
}

/** `null` außerhalb des Rahmens, etwa in Tests einer einzelnen Ansicht. */
export const FrameContext = createContext<Frame | null>(null);

/**
 * Meldet die Komponente, die das aufruft, als offenen Dialog an. Zurück kommt der Platz dafür und ob
 * schon ein weiterer darüber liegt.
 *
 * SAFETY: Everything below is locked for the keyboard as well. With the tab key somebody otherwise
 * gets to a button behind the dialog, and switches the machine on without seeing it.
 */
export function useDialogPlace(): { isCovered: boolean; layer: HTMLElement | null } {
  const id = useId();
  const frame = useContext(FrameContext);
  const open = frame?.open;
  useLayoutEffect(() => {
    return open?.(id);
  }, [id, open]);
  const above = frame?.dialogs.at(-1);
  return { isCovered: above !== undefined && above !== id, layer: frame?.layer ?? null };
}
