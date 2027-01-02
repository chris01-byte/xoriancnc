import { useMemo, useState } from 'react';

import type { Position } from '../../api/protocol';
import { Pane } from '../../components/pane';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { isAmbiguous } from '../../i18n/format';
import { FormPageContext, Labelled, type FormPage } from './fields';
import { formPages, isMissing, pageOf, stateOfPage, type FormPageId } from './form-pages';
import { labelOf } from './labels';
import { FormPageContent } from './pages';
import { problemText, type ProfileForm } from './use-profile-form';

interface ProfileFormPaneProps {
  form: ProfileForm;
  /** Hier stehen die Achsen gerade, `null` ohne Referenz. */
  here: Position | null;
  /** Gerade läuft eine Anfrage. */
  isBusy: boolean;
  name: string;
  /** Unter diesem Namen liegt es gleich beim Service. */
  storedName: string;
  /** Ob dort schon dasselbe steht wie hier. */
  isStored: boolean;
  onDetect: () => void;
  /** Was die Suche nach der Karte ergab. */
  detected: { message: string; fits: boolean | null } | null;
  /** Nach der letzten Seite geht es zur Prüfung. */
  onCheck: () => void;
  onName: (name: string) => void;
  onPage: (page: FormPageId) => void;
  onSave: () => void;
  page: FormPageId;
}

/** Die Seiten, auf denen jemand ein Profil ausfüllt, ohne etwas vom Dateiformat zu wissen. */
export function ProfileFormPane({
  detected,
  form,
  here,
  isBusy,
  isStored,
  name,
  onCheck,
  onDetect,
  onName,
  onPage,
  onSave,
  page,
  storedName,
}: ProfileFormPaneProps) {
  const [explained, setExplained] = useState<{ page: FormPageId; path: string } | null>(null);
  const context = useMemo<FormPage>(
    () => ({ form, explain: (path) => setExplained({ page, path }) }),
    [form, page],
  );
  const index = formPages.indexOf(page);
  const next = formPages[index + 1];
  const wrong = form.problems.filter(
    (problem) => pageOf(problem.path) === page && !isMissing(problem),
  );
  const unclear = Object.values(form.typed).find(isAmbiguous);
  return (
    <FormPageContext value={context}>
      <Pane
        aside={
          <span className="profile-form__name">
            <strong>{storedName}</strong>{' '}
            {isStored && Object.keys(form.typed).length === 0
              ? de.configuration.stored
              : de.configuration.notStored}
          </span>
        }
        className="profile-form"
        title={`${de.profile.title}: ${de.profile.pages[page]}`}
      >
        <nav aria-label={de.profile.title} className="profile-form__pages">
          {formPages.map((id) => {
            const state = form.isRead ? stateOfPage(form, id) : 'missing';
            return (
              <TouchButton
                aria-current={id === page ? 'page' : undefined}
                aria-label={`${de.profile.pages[id]}, ${de.profile.pageState[state]}`}
                data-state={state}
                key={id}
                onClick={() => onPage(id)}
              >
                {de.profile.pages[id]}
              </TouchButton>
            );
          })}
        </nav>
        {form.unreadable !== null ? (
          <p className="note" data-tone="danger" role="alert">
            {interpolate(de.profile.unreadable, { reason: form.unreadable })}
          </p>
        ) : !form.isRead ? (
          <p className="hint">{de.profile.reading}</p>
        ) : (
          <>
            <div className="profile-form__fields">
              {page === 'machine' ? (
                <Labelled label={de.profile.fields.name}>
                  <input
                    aria-label={de.profile.fields.name}
                    className="profile-input"
                    onChange={(event) => onName(event.currentTarget.value)}
                    onFocus={() => context.explain('name')}
                    value={name}
                  />
                </Labelled>
              ) : null}
              <FormPageContent form={form} here={here} page={page} />
              {page === 'machine' ? (
                <>
                  <TouchButton className="profile-form__here" disabled={isBusy} onClick={onDetect}>
                    {de.configuration.detect}
                  </TouchButton>
                  {detected === null ? null : (
                    <p className="note" data-tone={detected.fits === false ? 'danger' : undefined}>
                      {detected.message}
                    </p>
                  )}
                </>
              ) : null}
            </div>
            {wrong.length === 0 ? null : (
              <ul className="note profile-form__wrong" data-tone="caution" role="status">
                {wrong.map((problem) => (
                  <li key={`${problem.path} ${problem.expected}`}>
                    {interpolate(de.profile.otherPlace, {
                      label: labelOf(problem.path),
                      text: problemText(problem),
                    })}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {/* SAFETY: Always as high. A line that comes and goes would push the keys below it. */}
        <p aria-live="polite" className="profile-form__help" data-tone={unclear && 'caution'}>
          {unclear === undefined
            ? helpFor(explained?.page === page ? explained.path : null)
            : interpolate(de.profile.ambiguous, { text: unclear })}
        </p>
        <div className="actions">
          <TouchButton disabled={index === 0} onClick={() => onPage(formPages[index - 1] ?? page)}>
            {de.configuration.previous}
          </TouchButton>
          <TouchButton disabled={form.takeBack === null} onClick={() => form.takeBack?.()}>
            {de.profile.takeBack}
          </TouchButton>
          <TouchButton disabled={isBusy} onClick={onSave}>
            {de.configuration.saveDraft}
          </TouchButton>
          <TouchButton
            onClick={() => (next === undefined ? onCheck() : onPage(next))}
            tone="primary"
          >
            {next === undefined ? de.configuration.validate : de.configuration.next}
          </TouchButton>
        </div>
      </Pane>
    </FormPageContext>
  );
}

/** Erklärt ein Feld. Was beim Messtaster dasselbe heißt wie beim Taster, steht nur einmal da. */
function helpFor(path: string | null): string {
  const texts: Readonly<Record<string, string>> = de.profile.help;
  if (path === null) return de.profile.help.intro;
  const general = path.replace(/^axes\.[xyz]/, 'axes.*');
  return (
    texts[general] ??
    texts[general.replace(/^toolsetter/, 'probe')] ??
    texts[general.replace(/^spindle\.step_dir/, 'axes.*.drive')] ??
    texts[general.replace(/y_mm$/, 'x_mm')] ??
    de.profile.help.intro
  );
}
