import { describe, expect, it } from 'vitest';

import globalCss from '../src/styles/global.css?raw';

const sourceModules = import.meta.glob('../src/**/*.{ts,tsx}', {
  eager: true,
  import: 'default',
  query: '?raw',
}) as Record<string, string>;

describe('design tokens', () => {
  it('keeps hexadecimal colors in the central CSS theme or WebGL theme only', () => {
    const afterTokens = globalCss.slice(globalCss.indexOf('\n}\n') + 3);
    expect(afterTokens).not.toMatch(/#[0-9a-f]{3,8}/i);
    for (const [path, source] of Object.entries(sourceModules)) {
      if (path.endsWith('/styles/theme.ts')) continue;
      expect(source).not.toMatch(/#[0-9a-f]{3,8}/i);
    }
  });
});
