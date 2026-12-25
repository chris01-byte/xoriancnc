import { resolve } from 'node:path';

import ts from 'typescript';

import type { Damage } from './damage.ts';

/**
 * Fragt den TypeScript-Compiler nach einem eingebauten Fehler. Zurück kommt, was er daran falsch
 * findet, oder `null`.
 *
 * Ein Name, den es nicht mehr gibt, ein Aufruf mit zu wenig Angaben: So etwas zerbricht die Seite,
 * und dann wird irgendein Test rot. Bewiesen wäre damit nichts. Dass etwas nicht mehr benutzt wird,
 * ist dagegen erlaubt, denn oft besteht der Fehler genau darin.
 */
export function createCompiler(root: string): (damage: Damage, text: string) => string | null {
  const readConfig = ts.getParsedCommandLineOfConfigFile;
  const config = readConfig(resolve(root, 'tsconfig.app.json'), undefined, {
    ...ts.sys,
    onUnRecoverableConfigFileDiagnostic: ({ messageText }) => {
      throw new Error(ts.flattenDiagnosticMessageText(messageText, ' '));
    },
  });
  if (config === undefined) throw new Error('tsconfig.app.json fehlt');
  /** Der geänderte Text der einen Datei, in der gerade ein Fehler steckt. */
  let changed: { path: string; text: string } | null = null;
  let version = 0;
  const service = ts.createLanguageService({
    directoryExists: ts.sys.directoryExists,
    fileExists: ts.sys.fileExists,
    getDirectories: ts.sys.getDirectories,
    readDirectory: ts.sys.readDirectory,
    readFile: ts.sys.readFile,
    getCompilationSettings: () => config.options,
    getCurrentDirectory: () => root,
    getDefaultLibFileName: ts.getDefaultLibFilePath,
    getScriptFileNames: () => config.fileNames,
    getScriptSnapshot: (path) => {
      const text = path === changed?.path ? changed.text : ts.sys.readFile(path);
      return text === undefined ? undefined : ts.ScriptSnapshot.fromString(text);
    },
    getScriptVersion: (path) => (path === changed?.path ? String(version) : '0'),
  });
  return ({ file }, text) => {
    const path = resolve(root, 'src', file);
    if (!config.fileNames.includes(path)) return null; // Eine Stilvorlage.
    changed = { path, text };
    version += 1;
    const found = [
      ...service.getSyntacticDiagnostics(path),
      ...service.getSemanticDiagnostics(path),
    ].find(({ reportsUnnecessary }) => reportsUnnecessary === undefined);
    return found === undefined ? null : ts.flattenDiagnosticMessageText(found.messageText, ' ');
  };
}
