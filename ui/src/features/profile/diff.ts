/** So viele Zeilenpaare vergleicht ein Browser, ohne dass jemand es merkt. */
const mostPairs = 4_000_000;

/**
 * Nennt die Zeilen, in denen sich zwei Texte unterscheiden. Eine neue Zeile in der Mitte verschiebt
 * alle danach, ohne sie zu ändern. Sie stehen also nicht mit da.
 */
export function lineDiff(before: string, after: string): string[] {
  const old = before.split('\n');
  const now = after.split('\n');
  let start = 0;
  while (start < old.length && start < now.length && old[start] === now[start]) start += 1;
  let end = 0;
  while (
    end < old.length - start &&
    end < now.length - start &&
    old[old.length - 1 - end] === now[now.length - 1 - end]
  ) {
    end += 1;
  }
  const gone = old.slice(start, old.length - end);
  const come = now.slice(start, now.length - end);
  return gone.length * come.length > mostPairs
    ? [...gone.map(removed), ...come.map(added)]
    : compared(gone, come);
}

const removed = (line: string) => `- ${line}`;
const added = (line: string) => `+ ${line}`;

/** Behält so viele gemeinsame Zeilen wie möglich und nennt den Rest. */
function compared(gone: readonly string[], come: readonly string[]): string[] {
  const width = come.length + 1;
  // Je Paar von Zeilen: wie viele danach noch gemeinsam sein können.
  const common = new Uint32Array((gone.length + 1) * width);
  for (let row = gone.length - 1; row >= 0; row -= 1) {
    for (let column = come.length - 1; column >= 0; column -= 1) {
      const at = row * width + column;
      common[at] =
        gone[row] === come[column]
          ? (common[at + width + 1] ?? 0) + 1
          : Math.max(common[at + width] ?? 0, common[at + 1] ?? 0);
    }
  }
  const lines: string[] = [];
  let row = 0;
  let column = 0;
  while (row < gone.length || column < come.length) {
    const at = row * width + column;
    if (row < gone.length && column < come.length && gone[row] === come[column]) {
      row += 1;
      column += 1;
    } else if (
      column >= come.length ||
      (row < gone.length && (common[at + width] ?? 0) >= (common[at + 1] ?? 0))
    ) {
      lines.push(removed(gone[row] ?? ''));
      row += 1;
    } else {
      lines.push(added(come[column] ?? ''));
      column += 1;
    }
  }
  return lines;
}
