import { useCallback, useState } from 'react';

import { de, interpolate, rejectionText } from '../i18n/de';
import type { MachineStoreState, Message, Rejection } from './machine-store';

/** So heißt im Speicher dieses Tabs, bis wohin jemand die Meldungen gelesen hat. */
export const readKey = 'xorian.read-until';

/** Nenne alle Meldungen, die neuer sind als `readUntil`. Die neueste steht vorn. */
export function unreadMessages(
  messages: readonly Message[],
  readUntil: string | null,
): readonly Message[] {
  const read = messages.findIndex(({ event }) => event.event_id === readUntil);
  return read < 0 ? messages : messages.slice(0, read);
}

/**
 * Ob unter den ungelesenen außer dem Ausfall der Steuerung nichts Ernstes ist. Wer sie neu startet,
 * hat die Ursache gerade gelesen: Sie steht über der Taste.
 *
 * SAFETY: Nothing else counts as read with it. A fault of a drive from before stays in sight.
 */
export function isOnlyTheFailure(unread: readonly Message[]): boolean {
  return unread.every(({ event }) => event.severity === 'info' || event.name === 'control_failed');
}

/**
 * Nenne die Meldung für die Zeile in der Kopfzeile.
 *
 * SAFETY: A warning stays there until somebody has read it. The next harmless message would
 * otherwise push it out of sight within a second.
 */
export function mostImportant(
  messages: readonly Message[],
  unread: readonly Message[],
): Message | null {
  const by = (severity: string) => unread.find(({ event }) => event.severity === severity);
  return by('error') ?? by('warning') ?? messages[0] ?? null;
}

/**
 * Ob eine Meldung wichtiger ist als ein abgelehntes Kommando: ein Fehler, den noch niemand gelesen
 * hat, oder eine Warnung, die erst danach kam.
 *
 * SAFETY: A fault ends a held jog, and its next renewal is refused. „Kommando abgelehnt“ stood there
 * instead of „Der Antrieb der Achse X meldet eine Störung“.
 *
 * SAFETY: A profile that has not become active goes before every older fault. Behind one that the
 * operator knew already, nobody saw it, and the new profile passed for active (B-257).
 */
export function isOutrun(
  rejection: Rejection,
  messages: readonly Message[],
  unread: readonly Message[],
): boolean {
  const since = unreadMessages(messages, rejection.after).length;
  const isAboutAProfile = rejection.about === 'activation';
  return unread.some(({ event }, index) =>
    index < since ? event.severity !== 'info' : event.severity === 'error' && !isAboutAProfile,
  );
}

/** Nennt alles, was abgelehnt ist oder sonst nicht ging, das Neueste zuerst. */
export function rejectionsOf({
  activationError,
  commandError,
}: Pick<MachineStoreState, 'activationError' | 'commandError'>): readonly Rejection[] {
  return [commandError, activationError]
    .filter((one) => one !== null)
    .sort((one, other) => other.at.localeCompare(one.at));
}

/** Sagt, was abgelehnt wurde oder sonst nicht ging. */
export function rejectionLine(rejection: Rejection): string {
  return rejection.about === undefined
    ? interpolate(de.event.rejected, { reason: rejectionText(rejection) })
    : rejectionText(rejection);
}

/** Merkt sich, bis wohin gelesen ist, auch über ein Neuladen der Seite hinweg. */
export function useReadUntil(): [string | null, (eventId: string) => void] {
  const [readUntil, setReadUntil] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(readKey);
    } catch {
      return null; // Manche Browser erlauben keinen Speicher.
    }
  });
  const markRead = useCallback((eventId: string) => {
    setReadUntil(eventId);
    try {
      sessionStorage.setItem(readKey, eventId);
    } catch {
      // Dann gilt es nur bis zum Neuladen.
    }
  }, []);
  return [readUntil, markRead];
}
