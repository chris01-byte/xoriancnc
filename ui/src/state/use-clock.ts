import { useEffect, useState } from 'react';

/** Zähle die Sekunden mit, solange zu sehen ist, was davon abhängt. */
export function useClock(): number {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(performance.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
