/** Zahlen und Zeiten so, wie sie in deutschen Texten stehen. */
import { de, interpolate } from './de';

/** Länge ohne überflüssige Nullen, höchstens auf Tausendstel. */
export function formatMillimetres(value: number): string {
  // Das Plus macht aus -0 eine 0.
  return (Math.round(value * 1000) / 1000 + 0).toLocaleString('de-DE', {
    maximumFractionDigits: 3,
    useGrouping: false,
  });
}

/**
 * Liest eine Zahl mit Komma oder Punkt. Was keine ist, erfüllt danach keine Bedingung.
 *
 * Ein kopiertes „−3“ hat ein anderes Minus als die Tastatur.
 */
export function parseNumber(text: string): number {
  const number = text.trim().replace(/^[−–]/, '-').replace(',', '.');
  return number === '' ? Number.NaN : Number(number);
}

/**
 * Ob der Punkt darin auch die Tausender trennen kann: „24.000“ U/min ist für die einen 24, für die
 * anderen 24000.
 *
 * SAFETY: It was read as 24 and accepted without a word, and „1.600“ steps became 1.6 (B-427).
 */
export function isAmbiguous(text: string): boolean {
  return /^[-−–]?[1-9]\d{0,2}\.\d{3}$/.test(text.trim());
}

/** Länge mit immer drei Stellen, so wie sie im Programm steht. Nie „-0.000“. */
export function formatPosition(value: number): string {
  return (Math.round(value * 1000) / 1000 + 0).toFixed(3);
}

/**
 * Ganze Zahl ohne Punkt nach den Tausendern.
 *
 * SAFETY: The positions right beside have a decimal point, as in the program. „1.800“ mm/min would
 * look like a tiny feed there.
 */
export function formatWhole(value: number): string {
  return String(Math.round(value) + 0);
}

/** Uhrzeit, davor das Datum, wenn es nicht heute war. */
export function formatMoment(iso: string, now: Date = new Date(), withSeconds = false): string {
  const moment = new Date(iso);
  const time = moment.toLocaleTimeString('de-DE', {
    hour: '2-digit',
    minute: '2-digit',
    second: withSeconds ? '2-digit' : undefined,
  });
  if (moment.toDateString() === now.toDateString()) return time;
  const day = moment.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' });
  return `${day}, ${time}`;
}

/** Tag und Uhrzeit, immer mit dem Jahr. */
export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString('de-DE', {
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    month: '2-digit',
    year: 'numeric',
  });
}

/** Größe einer Datei oder eines Platzes. */
export function formatSize(bytes: number): string {
  const units = ['kB', 'MB', 'GB', 'TB'] as const;
  let size = Math.max(1, bytes / 1000);
  let unit = 0;
  while (size >= 1000 && unit < units.length - 1) {
    size /= 1000;
    unit += 1;
  }
  const rounded = size.toLocaleString('de-DE', { maximumFractionDigits: size < 10 ? 1 : 0 });
  return `${rounded} ${units[unit]}`;
}

/** Geschätzte Dauer. Genauer als auf fünf Sekunden ist sie nie. */
export function formatDuration(seconds: number): string {
  if (seconds < 100) {
    return interpolate(de.duration.seconds, { seconds: Math.max(5, Math.round(seconds / 5) * 5) });
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return interpolate(de.duration.minutes, { minutes });
  return interpolate(de.duration.hours, {
    hours: Math.floor(minutes / 60),
    minutes: String(minutes % 60).padStart(2, '0'),
  });
}

/** Wie lange schon nichts mehr kommt, in der größten Einheit, die noch etwas sagt. */
export function formatWaiting(seconds: number): string {
  if (seconds < 120) return interpolate(de.connectionLost.seconds, { seconds });
  const minutes = Math.floor(seconds / 60);
  if (minutes < 120) return interpolate(de.connectionLost.minutes, { minutes });
  return interpolate(de.connectionLost.hours, { hours: Math.floor(minutes / 60) });
}
