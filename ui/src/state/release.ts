import { useEffect } from 'react';

import type { MachineStoreState } from './machine-store';

/** Unter diesem Namen hat die Installation diese Seite gebaut. Beim Entwickeln hat sie keinen. */
const ownRelease = import.meta.env.VITE_RELEASE as string | undefined;
export const reloadedForKey = 'xorian.reloaded-for';

/**
 * Lädt die Seite neu, wenn der Service inzwischen aus einer anderen Version stammt (ADR-0033). Ein
 * Tablet zeigt sie sonst noch Tage nach einem Update.
 *
 * SAFETY: A page and a service that do not belong together may misunderstand each other. But it does
 * not reload while a stop is on its way: Nobody could stop until the page is back.
 */
export function useMatchingPage(
  state: Pick<MachineStoreState, 'connection' | 'isStopUnderway' | 'release' | 'stopNotice'>,
  own = ownRelease,
  reload: () => void = reloadPage,
): void {
  const { connection, isStopUnderway, release, stopNotice } = state;
  const mayReload = connection === 'online' && !isStopUnderway && stopNotice === null;
  useEffect(() => {
    if (!mayReload || !own || release === null || release === own) return;
    // Hilft es nicht, etwa weil dazwischen etwas die alte Seite aufhebt, geht es nicht endlos so.
    if (sessionStorage.getItem(reloadedForKey) === release) return;
    sessionStorage.setItem(reloadedForKey, release);
    reload();
  }, [mayReload, own, release, reload]);
}

const reloadPage = () => window.location.reload();
