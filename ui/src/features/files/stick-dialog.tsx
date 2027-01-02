import { useEffect, useState } from 'react';

import type { StorageApi, Stick, StickFile } from '../../api/storage-api';
import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMoment, formatSize } from '../../i18n/format';

export type FileKind = 'program' | 'backup';

const backupSuffix = '.xoriancnc.tar.gz';
/** So oft sieht der Dialog nach, ob jemand einen Stick eingesteckt hat. */
const looksEveryMs = 1000;

const isOfKind = (kind: FileKind, { path }: StickFile) =>
  path.toLowerCase().endsWith(backupSuffix) === (kind === 'backup');

/** Folgt den Sticks am Rechner der Maschine, solange der Dialog offen ist. */
function useSticks(api: StorageApi): { error: string | null; sticks: Stick[] | null } {
  const [state, setState] = useState<{ error: string | null; sticks: Stick[] | null }>({
    error: null,
    sticks: null,
  });
  useEffect(() => {
    const controller = new AbortController();
    let timer = 0;
    const look = async () => {
      try {
        const sticks = await api.sticks(controller.signal);
        if (!controller.signal.aborted) setState({ error: null, sticks });
      } catch (cause) {
        if (!controller.signal.aborted) setState({ error: messageFrom(cause), sticks: null });
      }
      // Erst danach die nächste Frage: Ein langsamer Stick bekommt nie zwei zugleich.
      if (!controller.signal.aborted) timer = window.setTimeout(() => void look(), looksEveryMs);
    };
    void look();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [api]);
  return state;
}

interface OpenFromStickProps {
  api: StorageApi;
  kind: FileKind;
  onClose: () => void;
  onFile: (file: File) => void;
  title: string;
}

/** Zeigt, was auf den Sticks liegt, und holt, was jemand antippt. */
export function OpenFromStick({ api, kind, onClose, onFile, title }: OpenFromStickProps) {
  const { error, sticks } = useSticks(api);
  const [problem, setProblem] = useState<string | null>(null);
  const [isReading, setIsReading] = useState(false);

  const open = async (stick: Stick, file: StickFile) => {
    setIsReading(true);
    setProblem(null);
    try {
      onFile(await api.readFromStick(stick.id, file.path));
    } catch (cause) {
      setProblem(messageFrom(cause));
      setIsReading(false);
    }
  };

  return (
    <Dialog className="stick-dialog" onCancel={onClose} title={title}>
      <Problem text={problem ?? error} />
      <WaitsForStick sticks={sticks} />
      {sticks?.map((stick) => {
        const files = stick.files.filter((file) => isOfKind(kind, file));
        return (
          <section key={stick.id}>
            <h3>{interpolate(de.sticks.called, { label: stick.label })}</h3>
            {files.length === 0 ? <p className="hint">{de.sticks.nothing[kind]}</p> : null}
            <ul className="stick-dialog__files">
              {files.map((file) => (
                <li key={file.path}>
                  <TouchButton disabled={isReading} onClick={() => void open(stick, file)}>
                    <span>{file.path}</span>
                    <small>
                      {formatMoment(file.modified_at)} · {formatSize(file.size_bytes)}
                    </small>
                  </TouchButton>
                </li>
              ))}
            </ul>
            {stick.is_complete ? null : <p className="hint">{de.sticks.tooMany}</p>}
          </section>
        );
      })}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.common.cancel}</TouchButton>
      </div>
    </Dialog>
  );
}

interface SaveToStickProps {
  api: StorageApi;
  file: File;
  onClose: () => void;
}

/** Fragt, auf welchen Stick, und sagt, wann er heraus darf. */
export function SaveToStick({ api, file, onClose }: SaveToStickProps) {
  const { error, sticks } = useSticks(api);
  const [problem, setProblem] = useState<string | null>(null);
  const [step, setStep] = useState<'choosing' | 'writing' | 'done'>('choosing');

  const write = async (stick: Stick) => {
    setStep('writing');
    setProblem(null);
    try {
      await api.writeToStick(stick.id, file);
      setStep('done');
    } catch (cause) {
      setProblem(messageFrom(cause));
      setStep('choosing');
    }
  };

  if (step === 'done') {
    return (
      <Dialog content={step} onCancel={onClose} title={de.sticks.saveTitle}>
        <p role="status">{interpolate(de.sticks.saved, { name: file.name })}</p>
        <div className="dialog__actions">
          <TouchButton onClick={onClose} tone="primary">
            {de.sticks.done}
          </TouchButton>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog
      className="stick-dialog"
      onCancel={step === 'writing' ? undefined : onClose}
      title={de.sticks.saveTitle}
    >
      <p>{file.name}</p>
      <Problem text={problem ?? error} />
      {step === 'writing' ? <p role="status">{de.sticks.writing}</p> : null}
      <WaitsForStick sticks={sticks} />
      <ul className="stick-dialog__files">
        {sticks?.map((stick) => (
          <li key={stick.id}>
            <TouchButton
              disabled={step === 'writing' || !stick.is_writable || stick.free_bytes < file.size}
              onClick={() => void write(stick)}
            >
              <span>{interpolate(de.sticks.called, { label: stick.label })}</span>
              <small>{roomOn(stick, file)}</small>
            </TouchButton>
          </li>
        ))}
      </ul>
      <div className="dialog__actions">
        <TouchButton disabled={step === 'writing'} onClick={onClose}>
          {de.common.cancel}
        </TouchButton>
      </div>
    </Dialog>
  );
}

function roomOn({ free_bytes: free, is_writable: isWritable }: Stick, file: File): string {
  if (!isWritable) return de.sticks.readOnly;
  const text = free < file.size ? de.sticks.full : de.sticks.free;
  return interpolate(text, { size: formatSize(free) });
}

function WaitsForStick({ sticks }: { sticks: Stick[] | null }) {
  return sticks?.length === 0 ? <p role="status">{de.sticks.none}</p> : null;
}

function Problem({ text }: { text: string | null }) {
  return text === null ? null : (
    <p className="note" data-tone="danger" role="alert">
      {text}
    </p>
  );
}

function messageFrom(cause: unknown): string {
  return cause instanceof Error ? cause.message : de.localErrors.invalidServiceResponse;
}
