import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createTabMemory, type SecretMemory } from '../src/state/secret-memory';

let memory: SecretMemory;
beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, '', '/');
  memory = createTabMemory();
});
afterEach(() => vi.restoreAllMocks());

const open = (address: string) => {
  window.history.replaceState(null, '', address);
  memory.takeFromAddress();
};
/** Nach dem Neuladen weiß die Seite nur noch, was im Speicher des Tabs steht. */
const reload = () => {
  memory = createTabMemory();
};

describe('Womit sich der Tab wieder anmeldet', () => {
  it('nimmt den Schlüssel von der Startseite und löscht ihn sofort aus der Adresse', () => {
    open('/?x=1#key=Ab-9_z');
    expect(window.location.href).toMatch(/\/\?x=1$/);
    expect(memory.read()).toBe('Ab-9_z');
    reload();
    expect(memory.read()).toBe('Ab-9_z');
    // Ein anderer Tab bekommt ihn nicht.
    expect(JSON.stringify(localStorage)).not.toContain('Ab-9_z');
  });

  it('SAFETY: ein alter Link im selben Tab ersetzt den Schlüssel nicht, der gilt', () => {
    // Sonst war „Stopp“ nach der nächsten Unterbrechung weg.
    memory.keep('gilt');
    open('/#key=von-gestern');
    expect(window.location.hash).toBe('');
    expect(memory.read()).toBe('gilt');
    reload();
    expect(memory.read()).toBe('gilt');
  });

  it('versucht es mit dem neuen, sobald der alte nicht mehr gilt', () => {
    memory.keep('alt');
    open('/#key=neu');
    reload();
    memory.forget('alt');
    expect(memory.read()).toBe('neu');
    memory.keep('neu');
    reload();
    expect(memory.read()).toBe('neu');
    memory.forget('neu');
    expect(memory.read()).toBeNull();
    reload();
    expect(memory.read()).toBeNull();
  });

  it('merkt sich ein falsches nicht neben dem, das gilt', () => {
    memory.offer('vertippt');
    memory.keep('gilt');
    memory.forget('gilt');
    expect(memory.read()).toBeNull();
    // Was gilt, steht nur einmal da. Sonst käme es nach dem Vergessen wieder.
    memory.keep('gilt');
    memory.offer('gilt');
    memory.forget('gilt');
    expect(memory.read()).toBeNull();
  });

  it('lässt andere Adressen in Ruhe und hält einen leeren Schlüssel für keinen', () => {
    open('/#abschnitt');
    expect(memory.read()).toBeNull();
    expect(window.location.hash).toBe('#abschnitt');
    open('/#key=');
    expect(memory.read()).toBeNull();
    expect(window.location.hash).toBe('');
  });

  it.each([
    ['gesperrten', 'SecurityError'],
    ['vollen', 'QuotaExceededError'],
  ])('SAFETY: behält ihn auch mit einem %s Speicher bis zum Neuladen', (_name, error) => {
    // Sonst verlangte die Seite nach jeder Unterbrechung eine Anmeldung, ohne „Stopp“.
    for (const work of ['getItem', 'setItem', 'removeItem'] as const) {
      vi.spyOn(Storage.prototype, work).mockImplementation(() => {
        throw new DOMException('geht nicht', error);
      });
    }
    reload();
    open('/#key=abc');
    expect(window.location.hash).toBe('');
    expect(memory.read()).toBe('abc');
    memory.keep('abc');
    expect(memory.read()).toBe('abc');
    memory.forget('abc');
    expect(memory.read()).toBeNull();
  });
});
