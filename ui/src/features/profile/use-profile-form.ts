import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type {
  ProfileApi,
  ProfileChange,
  ProfileEdit,
  ProfileValidationError,
  ProfileValues,
} from '../../api/profile-api';
import { de, interpolate } from '../../i18n/de';
import { labelOf } from './labels';

/** Das Profil im Editor, so wie es die Seiten zum Ausfüllen brauchen. */
export interface ProfileForm {
  /** Was darin steht. Was noch fehlt, fehlt auch hier. */
  values: ProfileValues;
  /** `false`, solange der Service den Text noch nicht gelesen hat. */
  isRead: boolean;
  /** Warum er ihn nicht lesen kann. */
  unreadable: string | null;
  /** Was an dieser Stelle oder darunter nicht stimmt, `null`, wenn nichts. */
  problemAt: (path: string) => ProfileValidationError | null;
  /** Ob hier noch etwas stehen muss. Fehlt ein ganzer Abschnitt, fehlt auch alles darin. */
  isMissing: (path: string) => boolean;
  problems: readonly ProfileValidationError[];
  /** Was jemand gerade tippt, nach Stelle. Erst beim Verlassen des Felds gilt es. */
  typed: Readonly<Record<string, string>>;
  type: (path: string, text: string) => void;
  /** Das Getippte sagt dasselbe, was schon dasteht. */
  forget: (path: string) => void;
  /** Trägt etwas ein. `done` nennt Felder, deren getippter Text damit erledigt ist. */
  apply: (changes: readonly ProfileChange[], done?: readonly string[]) => void;
  /** Nimmt die letzte Änderung zurück, `null`, wenn es auf diesen Seiten keine gab. */
  takeBack: (() => void) | null;
}

const nothing: ProfileValues = {};
/** So viele Änderungen lassen sich zurücknehmen. */
const mostSteps = 50;

/**
 * Hält die Seiten und den Text des Profils zusammen. Gerechnet wird im Service: Die Oberfläche kennt
 * kein TOML.
 *
 * SAFETY: One change after the other, each on top of the text that came back for the one before. Two
 * at once would both start from the old text, and the first would be gone without a word.
 */
export function useProfileForm({
  api,
  onProblem,
  onText,
  text,
}: {
  api: ProfileApi;
  /** Der Service konnte etwas nicht eintragen. */
  onProblem: (message: string) => void;
  /** `isBlank`: Es ist das leere Profil, mit dem jemand neu beginnt. Geändert hat er noch nichts. */
  onText: (text: string, isBlank: boolean) => void;
  /** Leer, solange es noch keines gibt. Dann beginnt es mit dem leeren Profil des Service. */
  text: string;
}): {
  form: ProfileForm;
  /** Wartet, bis alles Getippte im Text steht, und nennt ihn. */
  settle: () => Promise<string>;
} {
  const [answer, setAnswer] = useState<ProfileEdit | null>(null);
  const [typed, setTyped] = useState<Readonly<Record<string, string>>>({});
  /**
   * Was vor jeder Änderung dastand. Ein Tippen daneben leert sonst einen ganzen Abschnitt, etwa auf
   * „Simulator“ statt auf „Mesa-Karte“.
   */
  const [history, setHistory] = useState<readonly string[]>([]);
  const latest = useRef({ text, typed, onProblem, onText });
  useEffect(() => {
    latest.current = { ...latest.current, onProblem, onText };
  });
  const queue = useRef(Promise.resolve());
  /** Wie oft jemand ein anderes Profil geöffnet oder den Text woanders geändert hat. */
  const opened = useRef(0);

  const calculate = useCallback(
    (changes: readonly ProfileChange[]) => {
      // SAFETY: Somebody may open another profile before its turn comes. It does not belong to that.
      const mine = opened.current;
      queue.current = queue.current.then(async () => {
        if (mine !== opened.current) return;
        const from = latest.current.text;
        try {
          const edit = await api.edit(from === '' ? null : from, changes);
          if (mine !== opened.current) return;
          latest.current.text = edit.content;
          setAnswer(edit);
          if (changes.length > 0 && edit.content !== from) {
            setHistory((before) => [...before, from].slice(-mostSteps));
          }
          const isBlank = from === '' && changes.length === 0;
          if (edit.content !== from) latest.current.onText(edit.content, isBlank);
        } catch (cause) {
          const message = cause instanceof Error ? cause.message : '';
          latest.current.onProblem(message || de.localErrors.invalidServiceResponse);
        }
      });
      return queue.current;
    },
    [api],
  );

  // Ein anderer Text als der letzte aus dem Service: Jemand hat ein Profil geöffnet oder im
  // Expertenmodus geschrieben.
  useEffect(() => {
    if (answer !== null && answer.content === text) return;
    opened.current += 1;
    latest.current.text = text;
    const timer = setTimeout(() => void calculate([]), 0);
    return () => clearTimeout(timer);
    // Nur der Text zählt. Die Antwort darauf ändert ihn nicht mehr.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [calculate, text]);

  const type = useCallback((path: string, value: string) => {
    latest.current.typed = { ...latest.current.typed, [path]: value };
    setTyped(latest.current.typed);
  }, []);
  const apply = useCallback<ProfileForm['apply']>(
    (changes, done = []) => {
      const before = latest.current.typed;
      void calculate(changes).then(() => {
        // Was inzwischen weitergetippt ist, bleibt stehen.
        const now = { ...latest.current.typed };
        for (const path of done) if (now[path] === before[path]) delete now[path];
        latest.current.typed = now;
        setTyped(now);
      });
    },
    [calculate],
  );
  const forget = useCallback((path: string) => {
    const rest = { ...latest.current.typed };
    delete rest[path];
    latest.current.typed = rest;
    setTyped(rest);
  }, []);
  const settle = useCallback(async () => {
    await queue.current;
    const [unusable] = Object.keys(latest.current.typed);
    if (unusable !== undefined) {
      // SAFETY: The old number would stay in force, and whoever typed the new one would not know.
      throw new Error(interpolate(de.profile.noNumberAt, { label: labelOf(unusable) }));
    }
    return latest.current.text;
  }, []);

  const last = history.at(-1);
  const takeBack = useMemo(
    () =>
      last === undefined
        ? null
        : () => {
            latest.current.typed = {};
            setTyped({});
            setHistory((before) => before.slice(0, -1));
            latest.current.onText(last, false);
          },
    [last],
  );

  const isRead = answer !== null && answer.content === text;
  const problems = useMemo(() => answer?.errors ?? [], [answer]);
  const problemAt = useCallback(
    (path: string) =>
      problems.find((problem) => problem.path === path || isBelow(problem.path, path)) ?? null,
    [problems],
  );
  const isMissing = useCallback(
    (path: string) =>
      problems.some(
        (problem) =>
          problem.found === missing && (problem.path === path || isBelow(path, problem.path)),
      ),
    [problems],
  );
  const form = useMemo<ProfileForm>(
    () => ({
      values: answer?.values ?? nothing,
      isRead,
      unreadable: answer?.unreadable ?? null,
      problemAt,
      isMissing,
      problems,
      typed,
      type,
      forget,
      apply,
      takeBack,
    }),
    [answer, apply, forget, isMissing, isRead, problemAt, problems, takeBack, type, typed],
  );
  return { form, settle };
}

const isBelow = (path: string, section: string) => path.startsWith(`${section}.`);

/** Sagt in einem Satz, was an einer Stelle erwartet wird. */
export function problemText({ expected, found, message }: ProfileValidationError): string {
  return found === missing
    ? de.profile.stillMissing
    : interpolate(de.profile.wrong, { expected, message });
}

/** So nennt der Service, was er an einer Stelle fand, an der nichts steht. */
export const missing = 'nichts';
