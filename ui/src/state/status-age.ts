/** Ab diesem Alter sind Werte grau. */
export const staleAfterMs = 500;
/**
 * Ab diesem Alter zeigt die Oberfläche sie nicht mehr. Dieselbe Grenze zieht der Service bei jedem
 * Kommando, das nicht anhält.
 */
export const lostAfterMs = 2000;

/** So viel schneller läuft vielleicht die eine Uhr als die andere, in ms je ms. */
const clockDrift = 0.0005;
/** So viel älter als ihre Reise sind Werte höchstens: Der Service schickt sie alle 0,1 s. */
const serviceDelayMs = 200;
/** Dauert der Aufbau einer Verbindung länger, liegt es vielleicht an der Leitung. */
const slowOpeningMs = 1500;
/** Bis der erste Status da ist, ging viermal etwas über die Leitung. */
const tripsUntilFirstStatus = 4;

/**
 * Schätzt, wann die angezeigten Werte gemessen wurden, nach der Uhr dieses Geräts.
 *
 * Die Zeit des Service hat einen anderen Nullpunkt. Der kleinste Abstand zwischen Messung und
 * Ankunft, der je vorkam, gilt als der übliche. Kommt eine Nachricht um mehr später an, war sie
 * unterwegs oder ihre Werte lagen im Service fest.
 */
export class StatusAge {
  private measuredAt: number | null = null;
  private usualOffset: number | null = null;
  private latestOffset = 0;
  private receivedAt = 0;

  /**
   * Nimm die erste Messung einer neuen Verbindung auf. Vor `waitedMs` hat die Oberfläche sie
   * verlangt.
   *
   * Der bisherige Abstand gilt weiter. Sonst sähe eine Leitung, die erst seit dem Abriss langsam ist,
   * wieder gut aus. Nennt er ein Alter, das nicht sein kann, zählt der Service inzwischen anders,
   * etwa nach einem Neustart des Rechners.
   */
  public begin(sentAt: number, now: number, waitedMs: number): void {
    const offset = now - sentAt;
    const usual = this.expectedOffset(now);
    if (usual === null || usual >= offset || offset - usual > waitedMs + serviceDelayMs) {
      const assumedAge = waitedMs > slowOpeningMs ? waitedMs / tripsUntilFirstStatus : 0;
      this.usualOffset = offset - assumedAge;
      this.receivedAt = now;
    }
    this.receive(sentAt, now);
  }

  /** Nimm die Zeit einer Messung auf, die gerade ankommt. */
  public receive(sentAt: number, now: number): void {
    const offset = now - sentAt;
    this.usualOffset = Math.min(this.expectedOffset(now) ?? offset, offset);
    this.latestOffset = offset;
    this.receivedAt = now;
    this.measuredAt = sentAt + this.usualOffset;
  }

  /** Eine Antwort kam nach `roundTripMs`. Länger ist auch kein Status unterwegs. */
  public answered(roundTripMs: number): void {
    const oldest = roundTripMs + serviceDelayMs;
    if (this.usualOffset !== null) {
      this.usualOffset = Math.max(this.usualOffset, this.latestOffset - oldest);
    }
  }

  /** Nenne die Zeit der letzten Messung, `null`, wenn es noch keine gab. */
  public get lastMeasurement(): number | null {
    return this.measuredAt;
  }

  private expectedOffset(now: number): number | null {
    return this.usualOffset === null
      ? null
      : this.usualOffset + (now - this.receivedAt) * clockDrift;
  }
}
