/** Ab diesem Alter sind Werte grau. */
export const staleAfterMs = 500;
/**
 * Ab diesem Alter zeigt die Oberfläche sie nicht mehr. Dieselbe Grenze zieht der Service bei jedem
 * Kommando, das nicht anhält.
 */
export const lostAfterMs = 2000;

/** Aus so vielen Messungen zählt die beste. Bei einer je Sekunde laufen die Uhren kaum auseinander. */
export const clockSamples = 20;

/**
 * Sagt, wie alt die Werte einer Verbindung höchstens sind, nach der Uhr dieses Geräts.
 *
 * Die Zeit des Service hat einen anderen Nullpunkt. Deshalb fragt die Oberfläche ihn regelmäßig
 * danach. Seit sie gefragt hat, ist bei ihm höchstens so viel Zeit vergangen wie hier.
 *
 * SAFETY: Nothing is estimated. A slow line, a line that has always been slow and an answer that
 * never comes make the values look older than they are, never newer.
 */
export class StatusAge {
  /** So viel geht die Uhr des Service höchstens vor. */
  private readonly leads: number[] = [];
  private latest: { sentAt: number; receivedAt: number } | null = null;

  /** Was diese Verbindung liefert, hat der Service nicht vor `openedAt` gelesen. */
  public constructor(private readonly openedAt: number) {}

  /** Nimm die Zeit einer Messung auf, die gerade ankommt. */
  public receive(sentAt: number, receivedAt: number): void {
    this.latest = { sentAt, receivedAt };
  }

  /** Um `askedAt` hat die Oberfläche gefragt, und beim Service war es danach `serviceTime`. */
  public synchronise(askedAt: number, serviceTime: number): void {
    this.leads.push(serviceTime - askedAt);
    if (this.leads.length > clockSamples) this.leads.shift();
  }

  /** Nenne die früheste Zeit, zu der die letzten Werte gemessen sein können, sonst `null`. */
  public get lastMeasurement(): number | null {
    if (this.latest === null) return null;
    if (this.leads.length === 0) return this.openedAt;
    // Nach einem Standby, in dem die Uhr stand, zählte sonst nur noch die Uhr des Service.
    return Math.min(this.latest.receivedAt, this.latest.sentAt - Math.min(...this.leads));
  }
}
