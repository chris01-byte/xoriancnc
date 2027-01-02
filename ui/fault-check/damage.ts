/** Ein Fehler, den die Tests bemerken müssen: Aus `before` in einer Datei unter `src` wird `after`. */
export interface Damage {
  file: string;
  before: string;
  after: string;
}

/** Der Text der Datei mit dem Fehler darin. Die Stelle muss es genau einmal geben. */
export function damaged(text: string, { after, before, file }: Damage): string {
  const parts = text.split(before);
  if (parts.length !== 2) {
    throw new Error(`Stelle in ${file} ${parts.length - 1}-mal gefunden, erwartet einmal`);
  }
  return parts.join(after);
}
