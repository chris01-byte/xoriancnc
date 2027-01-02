import { useRef, useState } from 'react';

import type { BackupChange, RestorePlan, StorageApi } from '../../api/storage-api';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { Pane } from '../../components/pane';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatDate } from '../../i18n/format';
import { FilePicker, type FilePickerHandle } from '../files/file-picker';
import { useFileSaver } from '../files/use-file-saver';

interface BackupPageProps {
  api: StorageApi;
  /** Tut etwas und sagt dem Bediener, woran es scheitert. */
  ask: (work: () => Promise<void>) => Promise<void>;
  isBusy: boolean;
}

/** So viele Namen stehen je Zeile da. Alles Weitere ist nur noch eine Zahl. */
const shownNames = 12;

/** Sichert alles, was auf der Maschine eingerichtet ist, und spielt es zurück (ADR-0033). */
export function BackupPage({ api, ask, isBusy }: BackupPageProps) {
  const picker = useRef<FilePickerHandle>(null);
  const [plan, setPlan] = useState<RestorePlan | null>(null);
  /** Hier liegt der Stand von eben. Die Steuerung startet schon neu. */
  const [keptAs, setKeptAs] = useState<string | null>(null);
  const [save, stickDialog] = useFileSaver(api);

  return (
    <Pane className="backup" title={de.backup.title}>
      <p>{de.backup.text}</p>
      <p className="hint">{de.backup.advice}</p>
      <div className="actions">
        <TouchButton
          disabled={isBusy}
          onClick={() => void ask(async () => save(await api.backup()))}
        >
          {de.backup.save}
        </TouchButton>
        <TouchButton disabled={isBusy} onClick={() => picker.current?.open()}>
          {de.backup.restore}
        </TouchButton>
      </div>
      {isBusy ? <p role="status">{de.backup.working}</p> : null}
      {keptAs === null ? null : (
        <p className="note" data-tone="action" role="status">
          {interpolate(de.backup.restarting, { name: keptAs })}
        </p>
      )}
      <FilePicker
        api={api}
        kind="backup"
        label={de.backup.restore}
        onFile={(file) => {
          setKeptAs(null);
          void ask(async () => setPlan(await api.check(file)));
        }}
        ref={picker}
      />
      {stickDialog}
      {plan === null ? null : (
        <ConfirmDialog
          confirmLabel={de.backup.confirm}
          content={plan.plan_id}
          onCancel={() => setPlan(null)}
          onConfirm={() => {
            setPlan(null);
            void ask(async () => setKeptAs(await api.restore(plan.plan_id)));
          }}
          title={de.backup.planTitle}
        >
          <Plan plan={plan} />
        </ConfirmDialog>
      )}
    </Pane>
  );
}

/** Was danach anders ist. Bestätigt wird genau das. */
function Plan({ plan }: { plan: RestorePlan }) {
  const { after, before } = plan.active_profile;
  const called = (name: string | null) => name ?? de.backup.noProfile;
  return (
    <div className="backup-plan">
      <p>
        {interpolate(de.backup.from, {
          machine: plan.machine,
          release: plan.release,
          time: formatDate(plan.created_at),
        })}
      </p>
      {plan.is_this_machine ? null : (
        <p className="note" data-tone="caution">
          {de.backup.otherMachine}
        </p>
      )}
      {after === before ? null : (
        <p>{interpolate(de.backup.profile, { after: called(after), before: called(before) })}</p>
      )}
      {plan.changes.length === 0 ? <p>{de.backup.nothing}</p> : null}
      <dl>
        {plan.changes.map((change) => (
          <AreaChange change={change} key={change.area} />
        ))}
      </dl>
      <p>{de.backup.proofs[plan.proofs]}</p>
      {plan.has_other_hal_lines ? <p>{de.backup.halLines}</p> : null}
      <p>{de.backup.asksAgain}</p>
      <p>{de.backup.keeps}</p>
    </div>
  );
}

function AreaChange({ change }: { change: BackupChange }) {
  const kinds = ['new', 'changed', 'gone'] as const;
  return (
    <div>
      <dt>{de.backup.areas[change.area]}</dt>
      {kinds.map((kind) =>
        change[kind].length === 0 ? null : (
          <dd data-kind={kind} key={kind}>
            {interpolate(de.backup[kind], { names: listed(change[kind]) })}
          </dd>
        ),
      )}
    </div>
  );
}

function listed(names: readonly string[]): string {
  const text = names.slice(0, shownNames).join(', ');
  const count = names.length - shownNames;
  return count > 0 ? interpolate(de.backup.more, { count, names: text }) : text;
}
