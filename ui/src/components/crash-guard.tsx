import { Component, type ReactNode } from 'react';

import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

/** So lange steht da, was geschehen ist. Dann lädt sich die Seite neu. */
export const reloadsAfterMs = 4000;

interface CrashGuardProps {
  children: ReactNode;
  reload?: () => void;
}
interface CrashGuardState {
  /** Was im Fehlerbericht stehen soll, `null`, solange alles läuft. */
  error: string | null;
}

/**
 * Steht da, wenn die Oberfläche selbst zerbricht.
 *
 * SAFETY: With one error that nobody catches, React takes the whole page away, „Stopp“ included. The
 * screen was grey and empty, and on a screen without a keyboard nothing brings it back (B-433). So
 * here it says what still stops the machine, and the page comes back by itself.
 */
export class CrashGuard extends Component<CrashGuardProps, CrashGuardState> {
  public override state: CrashGuardState = { error: null };
  private timer: number | undefined;

  public static getDerivedStateFromError(error: unknown): CrashGuardState {
    return { error: error instanceof Error ? (error.stack ?? error.message) : String(error) };
  }

  public override componentDidCatch(): void {
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(this.reload, reloadsAfterMs);
  }

  public override componentWillUnmount(): void {
    window.clearTimeout(this.timer);
  }

  private readonly reload = () => {
    if (this.props.reload === undefined) window.location.reload();
    else this.props.reload();
  };

  public override render(): ReactNode {
    const { error } = this.state;
    if (error === null) return this.props.children;
    return (
      <main className="crash" role="alert">
        <h1>{de.crash.title}</h1>
        <p>{de.crash.stop}</p>
        <p>{de.crash.reloads}</p>
        <TouchButton onClick={this.reload} tone="primary">
          {de.crash.reload}
        </TouchButton>
        <details>
          <summary>{de.crash.details}</summary>
          <pre>{error}</pre>
        </details>
      </main>
    );
  }
}
