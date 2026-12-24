import type { CommandResponse } from '../api/protocol';

export type StopAction = 'program.stop' | 'machine.disable';

/** Was der Bediener über seinen Stopp wissen muss. */
export interface StopNotice {
  action: StopAction;
  /** `undelivered`: Niemand hat ihn bestätigt. `refused`: Der Service konnte ihn nicht ausführen. */
  state: 'undelivered' | 'refused';
  /** Ob er beim Wiederverbinden nachgeholt wird. */
  retrying: boolean;
  /** Was der Service dazu sagt. */
  reason: string | null;
}

/** So lange darf die Bestätigung brauchen. */
export const confirmationMs = 1000;
/** Danach könnte er eine Arbeit abbrechen, die inzwischen jemand anders begonnen hat. */
export const retryMs = 60_000;

interface OpenStop {
  action: StopAction;
  requestedAt: number;
  sentAt: number;
}

/**
 * Bringt Stopp und Ausschalten ans Ziel oder sagt, dass es nicht gelang.
 *
 * SAFETY: A stop that vanishes without a word is the worst that can happen here. Until the service
 * has confirmed it, the operator is told to use the emergency stop.
 */
export class StopCourier {
  private open: OpenStop | null = null;
  /** Was gerade zu lesen ist. */
  private notice: StopNotice | null = null;

  public constructor(
    private readonly deliver: (action: StopAction) => Promise<CommandResponse>,
    private readonly onNotice: (notice: StopNotice | null) => void,
    private readonly now: () => number,
  ) {}

  /** Verlange einen Stopp. Zurück kommt die Antwort auf den ersten Versuch. */
  public request(action: StopAction): Promise<CommandResponse> {
    // Ausschalten hält auch an. Ein Stopp danach nimmt es nicht zurück.
    const strongest = this.open?.action === 'machine.disable' ? this.open.action : action;
    this.open = { action: strongest, requestedAt: this.now(), sentAt: this.now() };
    return this.send(this.open);
  }

  /** Hole nach, was während der Unterbrechung verlangt wurde. */
  public connected(): void {
    if (this.open !== null && this.isRecent(this.open)) {
      this.open.sentAt = this.now();
      void this.send(this.open).catch(() => undefined);
    }
  }

  /** Sieh nach, ob eine Bestätigung überfällig ist. */
  public check(): void {
    if (this.open !== null && this.now() - this.open.sentAt >= confirmationMs) {
      this.report(this.open);
    }
  }

  /** Der Bediener hat es gelesen. */
  public dismiss(): void {
    this.open = null;
    this.show(null);
  }

  private send(stop: OpenStop): Promise<CommandResponse> {
    const answer = this.deliver(stop.action);
    answer.then(
      (response) => {
        if (this.open !== stop) return;
        this.open = null;
        this.show(
          response.status === 'accepted'
            ? null
            : {
                action: stop.action,
                state: 'refused',
                retrying: false,
                reason: response.message ?? null,
              },
        );
      },
      () => {
        if (this.open === stop) this.report(stop);
      },
    );
    return answer;
  }

  private report(stop: OpenStop): void {
    const retrying = this.isRecent(stop);
    if (this.notice?.state !== 'undelivered' || this.notice.retrying !== retrying) {
      this.show({ action: stop.action, state: 'undelivered', retrying, reason: null });
    }
  }

  private show(notice: StopNotice | null): void {
    if (notice !== this.notice) {
      this.notice = notice;
      this.onNotice(notice);
    }
  }

  private isRecent(stop: OpenStop): boolean {
    return this.now() - stop.requestedAt < retryMs;
  }
}
