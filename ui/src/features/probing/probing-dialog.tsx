import { useState } from 'react';

import {
  axes,
  type CommandParams,
  type ProbingKind,
  type ProbingResult,
  type ProbingState,
  type StatusData,
  type ToolEntry,
} from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate, rejectionText } from '../../i18n/de';
import { formatMoment } from '../../i18n/format';
import { isAllowed } from '../../state/action-availability';
import { useSettled } from '../../state/press-guard';
import type { CommandSender } from '../setup/use-continuous-jog';
import { touching } from './obstacle';
import { emptyForm, sidesWhile, type OrderForm } from './order';
import { Outcome } from './outcome';
import { Preparation, SketchKey } from './preparation';
import { Sketch } from './sketch';

interface ProbingDialogProps {
  /** Was er anbietet. */
  kinds: readonly ProbingKind[];
  onClose: () => void;
  /** Speichert ein Werkzeug mit neuen Maßen. Zurück kommt, warum es nicht ging. */
  onSave?: (entry: ToolEntry) => Promise<string | null>;
  onZero?: () => void;
  question: string;
  sendCommand: CommandSender;
  status: StatusData | null;
  title: string;
  /** Die Werkzeugtabelle. Zum Antasten am Teil braucht es sie nicht. */
  tools?: readonly ToolEntry[];
}

/**
 * Antasten und Messen: auswählen, vorbereiten, fahren, übernehmen (ADR-0031).
 *
 * Welcher Schritt gerade dran ist, sagt der Status. Läuft ein Ablauf, zeigt er das, wer auch immer ihn
 * gestartet hat, und sein Ergebnis steht danach da.
 *
 * SAFETY: While the axes move there is nothing to press in here. „Stopp“ in the header stops them.
 */
export function ProbingDialog({
  kinds,
  onClose,
  onSave,
  onZero,
  question,
  sendCommand,
  status,
  title,
  tools = [],
}: ProbingDialogProps) {
  const probing = status?.probing;
  const running = probing?.running ?? null;
  const latest = probing?.result ?? null;
  const result = latest !== null && kinds.includes(latest.kind) ? latest : null;
  const [kind, setKind] = useState<ProbingKind | null>(null);
  const [form, setForm] = useState<OrderForm>(emptyForm);
  const [problem, setProblem] = useState<string | null>(null);
  /** Dieses Ergebnis steht nicht von selbst da: Es war schon da, oder er wollte noch einmal. */
  const [setAside, setSetAside] = useState(result?.result_id ?? null);
  /** Das letzte, das zu sehen war. */
  const [seen, setSeen] = useState<ProbingResult | null>(null);
  /** Bis sich im Status etwas tut, ist das letzte Kommando noch unterwegs. */
  const [waitsWith, setWaitsWith] = useState<ProbingState | null>(null);
  const fresh = result !== null && result.result_id !== setAside ? result : null;
  if (fresh !== null && fresh !== seen) {
    setSeen(fresh);
    setKind(fresh.kind);
    setProblem(null);
  }
  // SAFETY: It lay there to be taken over, and now it no longer holds. It stays and says so.
  const shown = fresh ?? seen;

  const start = async (chosen: ProbingKind, params: CommandParams) => {
    setSeen(null);
    setProblem(null);
    setWaitsWith(probing ?? null);
    let why: string | null;
    try {
      const response = await sendCommand(`probe.${chosen}`, params);
      why = response.status === 'rejected' ? rejectionText(response) : null;
    } catch {
      why = de.localErrors.connectionLost;
    }
    if (why !== null) {
      setProblem(why);
      setWaitsWith(null);
    }
  };
  const again = () => {
    setSetAside(latest?.result_id ?? null);
    setSeen(null);
  };

  const [heading, content] =
    running !== null
      ? [de.probing.titles[running], 'running']
      : shown !== null
        ? [shown.failure === null ? de.probing.measured : de.probing.failed, shown.result_id]
        : kind !== null
          ? [de.probing.titles[kind], kind]
          : [title, 'choice'];
  // SAFETY: The second press of a double click hit a key of the next step. That chose where to go.
  const isSettled = useSettled(content);
  const sides = running === null ? null : sidesWhile(running, probing?.directions ?? {});
  return (
    <Dialog
      className="probing"
      content={content}
      onCancel={running === null ? onClose : undefined}
      title={heading}
    >
      {running !== null ? (
        <div className="probing__description" role="status">
          {sides === null ? null : <Sketch kind={running} sides={sides} />}
          <p className="note" data-tone="action">
            {de.probing.running}
          </p>
        </div>
      ) : (
        <fieldset className="step" disabled={!isSettled}>
          {shown !== null ? (
            <Outcome
              canApply={isAllowed(status, 'probe.apply')}
              isExpired={fresh === null}
              key={shown.result_id}
              onAgain={again}
              onClose={onClose}
              onSave={onSave}
              onZero={onZero}
              origins={status?.origins}
              result={shown}
              sendCommand={sendCommand}
              tools={tools}
              touches={touching(status)}
            />
          ) : kind !== null ? (
            <Preparation
              form={form}
              isUnderway={waitsWith !== null && waitsWith === probing}
              key={kind}
              kind={kind}
              onBack={() => {
                setKind(null);
                setProblem(null);
              }}
              onForm={(next) => {
                setForm(next);
                setProblem(null);
              }}
              onStart={({ params }) => void start(kind, params)}
              problem={problem}
              status={status}
              tools={tools}
            />
          ) : (
            <KindChoice
              kinds={kinds}
              last={result}
              onChoose={(chosen) => {
                setKind(chosen);
                setForm(emptyForm);
              }}
              onClose={onClose}
              onLast={() => setSetAside(null)}
              question={question}
            />
          )}
        </fieldset>
      )}
    </Dialog>
  );
}

/** Nennt ein Ergebnis. Es gibt immer nur eines, und zwei Kanten hießen gleich. */
function nameOf({ kind, spot }: ProbingResult): string {
  const name = de.probing.kinds[kind];
  const axis = axes.find((one) => spot?.[one] !== undefined);
  return kind === 'edge' && axis !== undefined
    ? interpolate(de.probing.inAxis, { axis: de.axis[axis], kind: name })
    : name;
}

/** Fragt, was er sucht oder misst. */
function KindChoice({
  kinds,
  last,
  onChoose,
  onClose,
  onLast,
  question,
}: {
  kinds: readonly ProbingKind[];
  /** Ein Ergebnis, das noch gilt. Vielleicht ist der Dialog zu früh zugegangen. */
  last: ProbingResult | null;
  onChoose: (kind: ProbingKind) => void;
  onClose: () => void;
  onLast: () => void;
  question: string;
}) {
  return (
    <>
      <p>{question}</p>
      <div className="probing__kinds">
        {kinds.map((kind) => (
          <TouchButton key={kind} onClick={() => onChoose(kind)}>
            <SketchKey kind={kind}>{de.probing.kinds[kind]}</SketchKey>
          </TouchButton>
        ))}
      </div>
      {last === null ? null : (
        <TouchButton onClick={onLast}>
          {interpolate(de.probing.last, {
            kind: nameOf(last),
            moment: formatMoment(last.measured_at),
          })}
        </TouchButton>
      )}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
      </div>
    </>
  );
}
