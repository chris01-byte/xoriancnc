import { useState, type ReactNode } from 'react';

import type { StorageApi } from '../../api/storage-api';
import { isMachineScreen } from '../../state/machine-screen';
import { SaveToStick } from './stick-dialog';

/**
 * Speichert eine Datei dort, wo jemand sie mitnehmen kann: überall als Download, am Rechner der
 * Maschine auf einem USB-Stick. Zurück kommt dazu der Dialog, der nach dem Stick fragt.
 */
export function useFileSaver(api: StorageApi): [(file: File) => void, ReactNode] {
  const [waiting, setWaiting] = useState<File | null>(null);
  const save = (file: File) => {
    if (isMachineScreen()) setWaiting(file);
    else download(file);
  };
  const dialog =
    waiting === null ? null : (
      <SaveToStick api={api} file={waiting} onClose={() => setWaiting(null)} />
    );
  return [save, dialog];
}

function download(file: File): void {
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = file.name;
  link.click();
  URL.revokeObjectURL(url);
}
