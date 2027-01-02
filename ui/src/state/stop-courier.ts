import type { CommandResponse } from '../api/protocol';

export type StopAction = 'program.stop' | 'machine.disable';

/** Was der Bediener über seinen Stopp wissen muss. */
export interface StopNotice {
  action: StopAction;
  /**
   * `undelivered`: Der Service hat ihn nicht. `unconfirmed`: Er hat ihn, meldet aber keinen
   * Stillstand. `refused`: Er konnte ihn nicht ausführen.
   */
  state: 'undelivered' | 'unconfirmed' | 'refused';
  /** Ob er beim Wiederverbinden nachgeholt wird. */
  retrying: boolean;
  /** Was der Service dazu sagt. */
  reason: string | null;
}

/** So lange darf es dauern, bis der Service sagt, dass er ihn hat. */
export const receiptMs = 1000;
/** So lange dürfen die Achsen danach bremsen. */
export const settlingMs = 5000;
/** Danach könnte er eine Arbeit abbrechen, die inzwischen jemand anders begonnen hat. */
export const retryMs = 60_000;

/** So heißt ein offener Stopp im Speicher dieses Tabs. */
export const storageKey = 'xorian.open-stop';

interface OpenStop {
  action: StopAction;
  id: string;
  requestedAt: Moment;
  sentAt: number;
  isReceived: boolean;
}

/** Was davon ein Neuladen der Seite übersteht. Nur die Uhr an der Wand läuft dabei weiter. */
type KeptStop = Pick<OpenStop, 'action' | 'id' | 'isReceived'> & { at: number };

/**
 * Zwei Uhren. Die eine springt nicht, wenn jemand die Zeit stellt, steht aber auf manchen Geräten im
 * Standby. Die andere läuft dort weiter.
 */
export interface Moment {
  steady: number;
  wall: number;
}

interface CourierOptions {
  createId: () => string;
  deliver: (action: StopAction, id: string, resent: boolean) => Promise<CommandResponse>;
  now: () => Moment;
  onNotice: (notice: StopNotice | null) => void;
  /** Ob gerade einer unterwegs ist, zu dem es weder Antwort noch Hinweis gibt. */
  onUnderway: (isUnderway: boolean) => void;
}

/**
 * Bringt Stopp und Ausschalten ans Ziel oder sagt, dass es nicht gelang.
 *
 * SAFETY: A stop that vanishes without a word is the worst that can happen here. Until the service
 * has it, the operator is told to use the emergency stop.
 */
export class StopCourier {
  private open: OpenStop | null = null;
  /** Was gerade zu lesen ist. */
  private notice: StopNotice | null = null;

  public constructor(private readonly options: CourierOptions) {
    this.restore();
  }

  /** Verlange einen Stopp. Zurück kommt die Antwort auf den ersten Versuch. */
  public request(action: StopAction): Promise<CommandResponse> {
    const requestedAt = this.options.now();
    const isOpen = this.open !== null && this.isRecent(this.open);
    const stop: OpenStop = {
      // Ausschalten hält auch an. Ein Stopp danach nimmt es nicht zurück.
      action: isOpen && this.open?.action === 'machine.disable' ? this.open.action : action,
      id: this.options.createId(),
      requestedAt,
      sentAt: requestedAt.steady,
      isReceived: false,
    };
    this.keep(stop);
    return this.send(stop, false);
  }

  /** Der Service hat ihn und führt ihn aus. Die Antwort kommt, wenn die Achsen stehen. */
  public received(id: string): void {
    if (this.open?.id === id) {
      this.open.isReceived = true;
      this.keep(this.open);
      this.show(null);
    }
  }

  /**
   * Hole nach, was während der Unterbrechung verlangt wurde. Hatte der Service es schon, sagt er nur
   * noch einmal, was daraus wurde.
   */
  public connected(): void {
    if (this.open !== null && this.isRecent(this.open)) {
      this.open.sentAt = this.options.now().steady;
      void this.send(this.open, true).catch(() => undefined);
    }
  }

  /** Sieh nach, ob etwas überfällig ist. */
  public check(): void {
    if (this.open === null) return;
    const waitedMs = this.options.now().steady - this.open.sentAt;
    if (waitedMs >= (this.open.isReceived ? settlingMs : receiptMs)) this.report(this.open);
  }

  /** Der Bediener hat es gelesen. */
  public dismiss(): void {
    this.keep(null);
    this.show(null);
  }

  private tellUnderway(): void {
    this.options.onUnderway(this.open !== null && this.notice === null);
  }

  /**
   * Merke den offenen Stopp über ein Neuladen der Seite hinweg.
   *
   * SAFETY: „Keine Verbindung“ is just when somebody reloads the page. It had promised to deliver
   * the stop later, and forgot it without a word.
   */
  private keep(stop: OpenStop | null): void {
    this.open = stop;
    try {
      if (stop === null) {
        sessionStorage.removeItem(storageKey);
      } else {
        const { action, id, isReceived, requestedAt } = stop;
        const kept: KeptStop = { action, id, isReceived, at: requestedAt.wall };
        sessionStorage.setItem(storageKey, JSON.stringify(kept));
      }
    } catch {
      // Manche Browser erlauben keinen Speicher. Dann gilt er nur bis zum Neuladen.
    }
    this.tellUnderway();
  }

  private restore(): void {
    const now = this.options.now();
    let kept: KeptStop | null = null;
    try {
      kept = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') as KeptStop | null;
    } catch {
      // Dann gibt es nichts nachzuholen.
    }
    if (kept === null) return;
    const { at, ...stop } = kept;
    const requestedAt = { steady: now.steady - (now.wall - at), wall: at };
    this.open = { ...stop, requestedAt, sentAt: now.steady };
    // Das steht sofort wieder da, auch wenn er längst verfallen ist. Gelesen hat es noch niemand.
    if (!this.open.isReceived) this.report(this.open);
  }

  private send(stop: OpenStop, resent: boolean): Promise<CommandResponse> {
    const answer = this.options.deliver(stop.action, stop.id, resent);
    answer.then(
      (response) => {
        if (this.open !== stop) return;
        this.keep(null);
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
        // Hat der Service ihn schon, wirkt er auch ohne Verbindung.
        if (this.open === stop && !stop.isReceived) this.report(stop);
      },
    );
    return answer;
  }

  private report(stop: OpenStop): void {
    const { action, isReceived } = stop;
    const state = isReceived ? 'unconfirmed' : 'undelivered';
    const retrying = !isReceived && this.isRecent(stop);
    const { notice } = this;
    if (notice?.action !== action || notice.state !== state || notice.retrying !== retrying) {
      this.show({ action, state, retrying, reason: null });
    }
  }

  private show(notice: StopNotice | null): void {
    if (notice !== this.notice) {
      this.notice = notice;
      this.options.onNotice(notice);
      this.tellUnderway();
    }
  }

  private isRecent({ requestedAt }: OpenStop): boolean {
    const { steady, wall } = this.options.now();
    return steady - requestedAt.steady < retryMs && wall - requestedAt.wall < retryMs;
  }
}
