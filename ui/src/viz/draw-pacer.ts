const slowFrameMs = 100;

/**
 * Bestimmt, in welchen Bildern neu gezeichnet wird.
 *
 * SAFETY: Ohne Grafikkarte dauert ein Bild eines großen Programms fast eine Sekunde, und so lange
 * wartet auch „Stopp“. Der Fortschritt darf die Seite deshalb höchstens ein Zehntel der Zeit kosten.
 */
export class DrawPacer {
  private drewLastFrame = false;
  private lastFrameAt = 0;
  private restUntil = 0;

  /**
   * Einmal je Bild aufrufen.
   *
   * @param now Zeitpunkt des Bilds in Millisekunden
   * @param outdated Das letzte Bild zeigt nicht mehr den jetzigen Stand.
   * @param turned Der Bediener bewegt gerade die Ansicht und wartet darauf.
   */
  public draws(now: number, outdated: boolean, turned: boolean): boolean {
    const sinceLastFrame = now - this.lastFrameAt;
    this.lastFrameAt = now;
    // Wie lange das Zeichnen dauerte, zeigt erst die Lücke bis zum nächsten Bild.
    if (this.drewLastFrame && sinceLastFrame > slowFrameMs) {
      this.restUntil = now + 9 * sinceLastFrame;
    }
    this.drewLastFrame = turned || (outdated && now >= this.restUntil);
    return this.drewLastFrame;
  }
}
