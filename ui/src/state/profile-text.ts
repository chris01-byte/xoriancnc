import { mesaBoards, type MesaBoard } from '../api/profile-api';

export type ControllerType = 'sim' | 'mesa';

/** Was der Assistent aus dem Text eines Profils zeigt. */
export interface ProfileFields {
  machineName: string;
  controller: ControllerType;
  mesaBoard: MesaBoard;
  mesaIp: string;
}

const usualIp = '192.168.1.121';

/**
 * Liest die Felder des Assistenten aus dem Text.
 *
 * SAFETY: The text is the profile, the fields only show it. The other way round a profile for a card
 * became one for the simulator without a word, because the assistant still had its old choice.
 */
export function readFields(text: string): ProfileFields {
  const board = readString(text, 'controller', 'board');
  return {
    machineName: readString(text, 'machine', 'name') ?? '',
    controller: readString(text, 'controller', 'type') === 'mesa' ? 'mesa' : 'sim',
    mesaBoard: mesaBoards.find((known) => known === board) ?? mesaBoards[0],
    mesaIp: readString(text, 'controller', 'ip') ?? '',
  };
}

/** Trägt eine Angabe des Assistenten in den Text ein. Alles andere bleibt, wie es dasteht. */
export function writeField<Name extends keyof ProfileFields>(
  text: string,
  name: Name,
  value: ProfileFields[Name],
): string {
  switch (name) {
    case 'machineName':
      return setString(text, 'machine', 'name', value);
    case 'mesaBoard':
      return setString(text, 'controller', 'board', value);
    case 'mesaIp':
      return setString(text, 'controller', 'ip', value);
    default:
      return withController(text, value);
  }
}

function withController(text: string, controller: string): string {
  const chosen = setString(text, 'controller', 'type', controller);
  if (controller !== 'mesa') {
    return ['board', 'ip'].reduce((rest, key) => removeKey(rest, 'controller', key), chosen);
  }
  const { mesaBoard, mesaIp } = readFields(text);
  const withBoard = setString(chosen, 'controller', 'board', mesaBoard);
  return setString(withBoard, 'controller', 'ip', mesaIp === '' ? usualIp : mesaIp);
}

/** Findet eine Angabe. Ohne sie steht `at` dort, wo sie hingehört, ohne Abschnitt am Ende. */
function find(lines: readonly string[], section: string, key: string) {
  const title = new RegExp(`^\\s*\\[\\s*${section}\\s*\\]`);
  const start = lines.findIndex((line) => title.test(line));
  if (start === -1) return { hasSection: false, isThere: false, at: lines.length };
  const assignment = new RegExp(`^\\s*${key}\\s*=`);
  for (let at = start + 1; at < lines.length; at += 1) {
    const line = lines[at] ?? '';
    if (/^\s*\[/.test(line)) break;
    if (assignment.test(line)) return { hasSection: true, isThere: true, at };
  }
  return { hasSection: true, isThere: false, at: start + 1 };
}

function setString(text: string, section: string, key: string, value: string): string {
  const lines = text.split('\n');
  const { at, hasSection, isThere } = find(lines, section, key);
  const line = `${key} = ${JSON.stringify(value)}`;
  if (!hasSection) return `${text.trimEnd()}\n\n[${section}]\n${line}\n`;
  lines.splice(at, isThere ? 1 : 0, line);
  return lines.join('\n');
}

function removeKey(text: string, section: string, key: string): string {
  const lines = text.split('\n');
  const { at, isThere } = find(lines, section, key);
  if (isThere) lines.splice(at, 1);
  return lines.join('\n');
}

function readString(text: string, section: string, key: string): string | null {
  const lines = text.split('\n');
  const { at, isThere } = find(lines, section, key);
  const [, quoted, plain] =
    (isThere ? lines[at] : undefined)?.match(/=\s*(?:("(?:[^"\\]|\\.)*")|'([^']*)')/) ?? [];
  if (quoted === undefined) return plain ?? null;
  try {
    return String(JSON.parse(quoted));
  } catch {
    // TOML kennt ein paar Zeichenfolgen mehr als JSON. Dann steht der Text eben so da.
    return quoted.slice(1, -1);
  }
}
