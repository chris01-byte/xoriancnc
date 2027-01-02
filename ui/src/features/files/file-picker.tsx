import { useImperativeHandle, useRef, useState, type Ref } from 'react';

import type { StorageApi } from '../../api/storage-api';
import { isMachineScreen } from '../../state/machine-screen';
import { OpenFromStick, type FileKind } from './stick-dialog';

export interface FilePickerHandle {
  /** Fragt nach einer Datei. */
  open(): void;
}

interface FilePickerProps {
  api: StorageApi;
  kind: FileKind;
  label: string;
  onFile: (file: File) => void;
  ref: Ref<FilePickerHandle>;
}

/** Was die Dateiauswahl des Browsers anbietet. Am Rechner der Maschine sucht der Service danach. */
const accepts: Record<FileKind, string> = {
  program: '.gcode,.nc,.ngc,text/plain',
  backup: '.gz,application/gzip',
};

/**
 * Fragt nach einer Datei: überall mit der Auswahl des Browsers, am Rechner der Maschine mit einer
 * eigenen Liste dessen, was auf einem USB-Stick liegt.
 */
export function FilePicker({ api, kind, label, onFile, ref }: FilePickerProps) {
  const input = useRef<HTMLInputElement>(null);
  const [isOpen, setIsOpen] = useState(false);
  const usesSticks = isMachineScreen();
  useImperativeHandle(ref, () => ({
    open: () => (usesSticks ? setIsOpen(true) : input.current?.click()),
  }));
  if (usesSticks) {
    return isOpen ? (
      <OpenFromStick
        api={api}
        kind={kind}
        onClose={() => setIsOpen(false)}
        onFile={(file) => {
          setIsOpen(false);
          onFile(file);
        }}
        title={label}
      />
    ) : null;
  }
  return (
    <input
      accept={accepts[kind]}
      aria-label={label}
      hidden
      onChange={(event) => {
        const file = event.currentTarget.files?.item(0) ?? null;
        event.currentTarget.value = '';
        if (file !== null) onFile(file);
      }}
      ref={input}
      type="file"
    />
  );
}
