import { useState } from 'react';

import type { StatusData } from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { ProbeDialog, type ProbeDialogKind } from '../../components/probe-dialog';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import type { Message } from '../../state/machine-store';
import type { CommandSender } from './use-continuous-jog';

interface ProbeChoiceProps {
  messages: readonly Message[];
  onClose: () => void;
  sendCommand: CommandSender;
  status: StatusData | null;
}

const kinds = ['edge', 'corner', 'bore'] as const satisfies readonly ProbeDialogKind[];

/** Fragt, was angetastet wird, und öffnet dann den Dialog dafür. */
export function ProbeChoice({ messages, onClose, sendCommand, status }: ProbeChoiceProps) {
  const [kind, setKind] = useState<ProbeDialogKind | null>(null);
  if (kind !== null) {
    return (
      <ProbeDialog
        kind={kind}
        messages={messages}
        onClose={onClose}
        sendCommand={sendCommand}
        status={status}
      />
    );
  }
  return (
    <Dialog onCancel={onClose} title={de.setup.probing}>
      <div className="dialog__actions">
        {kinds.map((name) => (
          <TouchButton key={name} onClick={() => setKind(name)}>
            {de.probe[name]}
          </TouchButton>
        ))}
      </div>
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.common.cancel}</TouchButton>
      </div>
    </Dialog>
  );
}
