import type { CDPSession, Page } from '@playwright/test';

interface Place {
  x: number;
  y: number;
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
    this.down.delete(id);
    await this.send('touchEnd');
  }

  private async send(type: 'touchStart' | 'touchMove' | 'touchEnd'): Promise<void> {
    const touchPoints = [...this.down].map(([id, { x, y }]) => ({ id, x, y }));
    await this.session.send('Input.dispatchTouchEvent', { type, touchPoints });
  }
}
