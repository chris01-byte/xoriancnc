import { useEffect, useState } from 'react';

import { de } from '../i18n/de';
import { useTheme } from '../state/theme';
import { TouchButton } from './touch-button';

/** Uhr dieses Geräts und Umschalter zwischen hell und dunkel, unten rechts im Rahmen. */
export function Clock() {
  const [now, setNow] = useState(() => new Date());
  const [theme, toggleTheme] = useTheme();
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <TouchButton
      aria-label={theme === 'dark' ? de.theme.toLight : de.theme.toDark}
      className="clock"
      onClick={toggleTheme}
    >
      <time dateTime={now.toISOString()}>
        <small>{now.toLocaleDateString('de-DE', { dateStyle: 'medium' })}</small>
        {now.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })}
      </time>
      <svg aria-hidden="true" className="shape" viewBox="0 0 24 24">
        <path
          d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm0 2.2v15.6a7.8 7.8 0 0 1 0-15.6z"
          fillRule="evenodd"
        />
      </svg>
    </TouchButton>
  );
}
