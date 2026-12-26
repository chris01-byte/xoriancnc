/**
 * Sagt, ob jemand Esc gedrückt hat.
 *
 * SAFETY: By its place on the keyboard as well. After an accent the browser may call it „Process“,
 * because the key belongs to the unfinished letter.
 */
export function isEscape({ code, key }: Pick<KeyboardEvent, 'code' | 'key'>): boolean {
  return key === 'Escape' || code === 'Escape';
}
