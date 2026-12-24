/** Ab diesem Alter sind Werte grau. */
export const staleAfterMs = 500;
/**
 * Ab diesem Alter zeigt die Oberfläche sie nicht mehr. Dieselbe Grenze zieht der Service bei jedem
 * Kommando, das nicht anhält.
 */
export const lostAfterMs = 2000;

/** So viel schneller läuft vielleicht die eine Uhr als die andere, in ms je ms. */
const clockDrift = 0.001;

/**
 * Schätzt, wann die angezeigten Werte gemessen wurden, nach der Uhr dieses Geräts.
 *
 * Die Zeit des Service hat einen anderen Nullpunkt. Der kleinste Abstand zwischen Messung und
 * Ankunft, der je vorkam, gilt als der übliche. Kommt eine Nachricht um mehr später an, war sie
 * unterwegs oder ihre Werte lagen im Service fest.
 */
export class StatusAge {
  private measuredAt: number | null = null;
  private usualOffset = Number.POSITIVE_INFINITY;
  private receivedAt = 0;

  /** Nimm die Zeit einer Messung auf, die gerade ankommt. */
  public receive(sentAt: number, now: number): void {
    const usual = this.usualOffset + (now - this.receivedAt) * clockDrift;
    this.usualOffset = Math.min(usual, now - sentAt);
    this.receivedAt = now;
    this.measuredAt = sentAt + this.usualOffset;
  }

  /** Beginne neu. Nach einem Neustart zählt der Service anders. */
  public restart(): void {
    this.usualOffset = Number.POSITIVE_INFINITY;
  }

  /** Nenne die Zeit der letzten Messung, `null`, wenn es noch keine gab. */
  public get lastMeasurement(): number | null {
    return this.measuredAt;
  }
}
