import { useCallback, useEffect, useRef, useState } from 'react';

import type { ApiEvent, ToolEntry } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { TouchButton } from './touch-button';

interface ToolChangeDialogProps {
  events: readonly ApiEvent[];
  onDismiss: (eventId: string) => void;
  sendCommand: CommandSender;
}

/** Ein verlangtes Werkzeug. Ohne `details` soll die Spindel leer werden (T0). */
interface RequestedTool {
  details: ToolEntry | null;
  tool: number;
}

/**
 * Zeigt einen vom Service erneut lieferbaren, quittierbaren M6-Werkzeugwechsel.
 *
 * SAFETY: No key confirms it. Enter used to do so everywhere on the page, even on „Programm
 * stoppen“ (B-16), and axes and spindle started while a hand was at the tool.
 */
export function ToolChangeDialog({ events, onDismiss, sendCommand }: ToolChangeDialogProps) {
  const event = events.find(
    (candidate) => candidate.name === 'tool_change_request' && candidate.requires_ack,
  );
  const tool = event === undefined ? null : toolFromEvent(event);
  const eventId = event?.event_id;
  const [submitting, setSubmitting] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Sonst bekäme noch der zuletzt benutzte Knopf der Ansicht darunter die Tasten.
    dialogRef.current?.focus();
  }, [eventId]);

  const acknowledge = useCallback(async () => {
    if (event === undefined || tool === null || submitting) return;
    setSubmitting(true);
    try {
      const response = await sendCommand('event.ack', { event_id: event.event_id });
      if (response.status === 'accepted') {
        onDismiss(event.event_id);
      }
    } catch {
      // The persistent event is replayed by the service after a reconnect.
    } finally {
      setSubmitting(false);
    }
  }, [event, onDismiss, sendCommand, submitting, tool]);

  const stopProgram = useCallback(async () => {
    if (event === undefined || submitting) return;
    setSubmitting(true);
    try {
      // SAFETY: This remains an immediate program.abort path while M6 is waiting.
      const response = await sendCommand('program.stop', {});
      if (response.status === 'accepted') {
        onDismiss(event.event_id);
      }
    } catch {
      // The operator can retry the service-owned stop action after reconnect.
    } finally {
      setSubmitting(false);
    }
  }, [event, onDismiss, sendCommand, submitting]);

  if (event === undefined || tool === null) {
    return null;
  }

  return (
    <div
      aria-label={de.toolChange.title}
      aria-modal="true"
      className="dialog-backdrop"
      ref={dialogRef}
      role="dialog"
      tabIndex={-1}
    >
      <section className="confirm-dialog tool-change-dialog">
        <h2>{de.toolChange.title}</h2>
        {tool.details === null ? (
          <p>{de.toolChange.emptySpindle}</p>
        ) : (
          <>
            <p>{interpolate(de.toolChange.instruction, { tool: tool.tool })}</p>
            <dl className="tool-change-dialog__facts">
              <div>
                <dt>{de.tools.type}</dt>
                <dd>{de.tools.types[tool.details.type]}</dd>
              </div>
              <div>
                <dt>{de.tools.comment}</dt>
                <dd>{tool.details.comment || de.common.unknown}</dd>
              </div>
            </dl>
          </>
        )}
        <div className="confirm-dialog__actions">
          <TouchButton disabled={submitting} onClick={() => void stopProgram()} tone="danger">
            {de.toolChange.stop}
          </TouchButton>
          <TouchButton disabled={submitting} onClick={() => void acknowledge()} tone="primary">
            {tool.details === null ? de.toolChange.continueEmpty : de.toolChange.continue}
          </TouchButton>
        </div>
      </section>
    </div>
  );
}

function toolFromEvent(event: ApiEvent): RequestedTool | null {
  const value = event.data;
  if (value?.tool === 0) {
    return { details: null, tool: 0 };
  }
  if (
    value === undefined ||
    !Number.isInteger(value.tool) ||
    !Number.isInteger(value.pocket) ||
    !isToolType(value.type) ||
    !isFiniteNumber(value.length_mm) ||
    !isFiniteNumber(value.diameter_mm) ||
    typeof value.comment !== 'string'
  ) {
    return null;
  }
  const details: ToolEntry = {
    tool: value.tool as number,
    pocket: value.pocket as number,
    type: value.type,
    length_mm: value.length_mm as number,
    diameter_mm: value.diameter_mm as number,
    comment: value.comment,
  };
  return { details, tool: details.tool };
}

function isToolType(value: unknown): value is keyof typeof de.tools.types {
  return value === 'end_mill' || value === 'drill' || value === 'face_mill' || value === 'other';
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
