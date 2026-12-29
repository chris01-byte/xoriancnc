import { mesaBoards, type MesaBoard } from '../api/profile-api';

export type ControllerType = 'sim' | 'mesa';

/** Was der Assistent aus dem Text eines Profils zeigt. Was dort fehlt, ist leer oder `null`. */
export interface ProfileFields {
  machineName: string;
  controller: ControllerType | null;
  mesaBoard: MesaBoard | null;
  mesaIp: string;
}

const controllerTypes = ['sim', 'mesa'] as const;

/**
 * Liest die Felder des Assistenten aus dem Text, `null`, wenn er anders geschrieben ist als üblich.
 *
 * SAFETY: The text is the profile, the fields only show it. The other way round a profile for a card
 * became one for the simulator without a word, because the assistant still had its old choice. And
 * nothing is guessed: Next to `controller = { type = "mesa" }` it said „Simulator“.
 */
export function readFields(text: string): ProfileFields | null {
  if (!isWrittenAsUsual(text)) return null;
  try {
    const type = readString(text, 'controller', 'type');
    const board = readString(text, 'controller', 'board');
    return {
      machineName: readString(text, 'machine', 'name') ?? '',
      controller: controllerTypes.find((known) => known === type) ?? null,
      mesaBoard: mesaBoards.find((known) => known === board) ?? null,
      mesaIp: readString(text, 'controller', 'ip') ?? '',
    };
  } catch {
    // TOML kennt ein paar Zeichenfolgen mehr als JSON.
    return null;
  }
}

/** Trägt eine Angabe des Assistenten in den Text ein. Alles andere bleibt, wie es dasteht. */
export function writeField<Name extends keyof ProfileFields>(
  text: string,
  name: Name,
  value: NonNullable<ProfileFields[Name]>,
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

/** SAFETY: Card and address are for a human to name. A 7i95 came back from „Simulator“ as a 7i76E. */
function withController(text: string, controller: string): string {
  const chosen = setString(text, 'controller', 'type', controller);
  const unused = controller === 'mesa' ? [] : ['board', 'ip'];
  return unused.reduce((rest, key) => removeKey(rest, 'controller', key), chosen);
}

/**
 * Ob Steuerung und Maschine so dastehen, wie der Assistent sie liest: je ein Abschnitt in eckigen
 * Klammern, darunter eine Angabe je Zeile. TOML erlaubt mehr, und der Service liest alles davon.
 */
function isWrittenAsUsual(text: string): boolean {
  // Darin könnte auch etwas stehen, was nur wie ein Abschnitt aussieht.
  if (/"""|'''/.test(text)) return false;
  let section = '';
  for (const line of text.split('\n')) {
    const title = /^\s*\[+\s*([^\]]*?)\s*\]/.exec(line)?.[1];
    const key = /^\s*([^#=]+?)\s*=/.exec(line)?.[1];
    if (title !== undefined) {
      if (/["']/.test(title)) return false;
      section = title;
    } else if (key !== undefined && section === '') {
      if (/^["']?(?:controller|machine)["']?\s*(?:\.|$)/.test(key)) return false;
    } else if (key !== undefined && (section === 'controller' || section === 'machine')) {
      if (!/^[\w-]+$/.test(key)) return false;
    }
  }
  return true;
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

/** Was vor dem Wert steht und was dahinter, meist ein Kommentar. */
const aroundValue = /^([^=]*=\s*)(?:"(?:[^"\\]|\\.)*"|'[^']*'|[^#]*?)(\s*(?:#[^]*)?)$/;

function setString(text: string, section: string, key: string, value: string): string {
  const lines = text.split('\n');
  const { at, hasSection, isThere } = find(lines, section, key);
  const [, before = `${key} = `, behind = ''] =
    (isThere ? lines[at] : undefined)?.match(aroundValue) ?? [];
  // Hier hat gerade jemand gewählt. Ein „TODO“ dahinter ist damit erledigt.
  const line = before + JSON.stringify(value) + behind.replace(/\s*#.*TODO.*/, '');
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
  return quoted === undefined ? (plain ?? null) : String(JSON.parse(quoted));
}
