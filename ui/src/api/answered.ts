/** So lange darf der Service für eine Antwort brauchen. Eine Karte zu fragen dauert Sekunden. */
const answersWithinMs = 15_000;

/**
 * Wartet auf die ganze Antwort, aber nicht ewig. Klemmt die Platte des Service, kommt gar keine, und
 * niemand erführe, worauf die Seite wartet.
 *
 * @param ask Fragt und bricht ab, wenn das Signal es sagt.
 * @param tooLate Der Fehler, wenn keine Antwort kam.
 * @param given Bricht schon vorher ab, etwa weil etwas anderes gewählt ist.
 */
export async function answered<Answer>(
  ask: (signal: AbortSignal) => Promise<Answer>,
  tooLate: () => Error,
  given?: AbortSignal,
): Promise<Answer> {
  const patience = new AbortController();
  const stop = () => patience.abort();
  if (given?.aborted === true) stop();
  given?.addEventListener('abort', stop);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const neverCame = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(tooLate());
      stop();
    }, answersWithinMs);
  });
  try {
    return await Promise.race([ask(patience.signal), neverCame]);
  } finally {
    clearTimeout(timer);
    given?.removeEventListener('abort', stop);
  }
}
