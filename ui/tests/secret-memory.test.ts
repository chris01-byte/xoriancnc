import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { tabMemory } from '../src/state/secret-memory';

beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, '', '/');
});
afterEach(() => vi.restoreAllMocks());

describe('Womit sich der Tab wieder anmeldet', () => {
  it('nimmt den Schlüssel von der Startseite und löscht ihn aus der Adresse', () => {
    window.history.replaceState(null, '', '/?x=1#key=Ab-9_z');

    expect(tabMemory.read()).toBe('Ab-9_z');
    expect(window.location.href).toMatch(/\/\?x=1$/);
    // Nach dem Neuladen steht er nicht mehr in der Adresse und gilt trotzdem.
    expect(tabMemory.read()).toBe('Ab-9_z');
    // Ein anderer Tab bekommt ihn nicht.
    expect(JSON.stringify(localStorage)).not.toContain('Ab-9_z');
  });

  it('nimmt den neuen, wenn jemand in diesem Tab die Startseite noch einmal öffnet', () => {
    tabMemory.keep('alt');
    window.history.replaceState(null, '', '/#key=neu');
    expect(tabMemory.read()).toBe('neu');
  });

  it('lässt andere Adressen in Ruhe und hält einen leeren Schlüssel für keinen', () => {
    window.history.replaceState(null, '', '/#abschnitt');
    expect(tabMemory.read()).toBeNull();
    expect(window.location.hash).toBe('#abschnitt');
    window.history.replaceState(null, '', '/#key=');
    expect(tabMemory.read()).toBeNull();
  });

  it('vergisst einen, der nicht gilt', () => {
    tabMemory.keep('falsch');
    tabMemory.forget();
    expect(tabMemory.read()).toBeNull();
  });

  it('kommt ohne Speicher aus, wenn der Browser ihn sperrt', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('gesperrt', 'SecurityError');
    });
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('gesperrt', 'SecurityError');
    });
    window.history.replaceState(null, '', '/#key=abc');
    expect(tabMemory.read()).toBeNull();
    expect(window.location.hash).toBe('');
  });
});
