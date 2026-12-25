import { useCallback, useState } from 'react';

import type { Message, Rejection } from './machine-store';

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
 * Ob seit einem abgelehnten Kommando eine Warnung oder ein Fehler kam, den noch niemand gelesen hat.
 *
 * SAFETY: One refused jog kept the fault of the spindle drive out of sight until somebody opened the
 * list.
 */
export function isOutrun(
  rejection: Rejection,
  messages: readonly Message[],
  unread: readonly Message[],
): boolean {
  const since = unreadMessages(messages, rejection.after).length;
  return unread.slice(0, since).some(({ event }) => event.severity !== 'info');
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
