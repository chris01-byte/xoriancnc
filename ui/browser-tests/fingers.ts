import type { CDPSession, Page } from '@playwright/test';

interface Place {
  x: number;
  y: number;
  /** Wie breit der Finger aufliegt. Der Browser rückt ihn damit auf die nächste Taste. */
  radius?: number;
}

/** Mehrere Finger auf einmal. Playwright selbst kennt nur einen. */
export class Fingers {
  private readonly down = new Map<number, Place>();

  private constructor(private readonly session: CDPSession) {}

  public static async on(page: Page): Promise<Fingers> {
    return new Fingers(await page.context().newCDPSession(page));
  }

  public async press(id: number, place: Place): Promise<void> {
    this.down.set(id, place);
    await this.send('touchStart');
  }

  public async move(id: number, place: Place): Promise<void> {
    this.down.set(id, place);
    await this.send('touchMove');
  }

  public async lift(id: number): Promise<void> {
    const place = this.down.get(id)!;
    this.down.delete(id);
    // Beim Loslassen nennt die Liste nur den Finger, der geht, sonst alle, die aufliegen.
    await this.send('touchEnd', [[id, place]]);
  }

  private async send(
    type: 'touchStart' | 'touchMove' | 'touchEnd',
    fingers: readonly (readonly [number, Place])[] = [...this.down],
  ): Promise<void> {
    const touchPoints = fingers.map(([id, { x, y, radius = 8 }]) => ({
      ...{ id, x, y },
      ...{ radiusX: radius, radiusY: radius },
    }));
    await this.session.send('Input.dispatchTouchEvent', { type, touchPoints });
  }
}
