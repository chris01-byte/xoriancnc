import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './app';
import { CrashGuard } from './components/crash-guard';
import { restoreTheme } from './state/theme';
import './styles/index.css';

const rootElement = document.getElementById('root');

if (rootElement === null) {
  throw new Error('Missing application root.');
}

restoreTheme();
createRoot(rootElement).render(
  <StrictMode>
    <CrashGuard>
      <App />
    </CrashGuard>
  </StrictMode>,
);
