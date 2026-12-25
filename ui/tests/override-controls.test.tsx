import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import { OverrideControls } from '../src/components/override-controls';
import { de } from '../src/i18n/de';
import { acceptedResponse, baseStatus } from './fixtures';

afterEach(cleanup);

describe('Overrides', () => {
  it('schickt je Regler ein Kommando auf einmal und danach den letzten Wert', async () => {
    const sent: [string, number][] = [];
    const answers: ((response: CommandResponse) => void)[] = [];
    render(
      <OverrideControls
        disabled={false}
        onSet={(target, value) => {
          sent.push([target, value]);
          return new Promise((resolve) => answers.push(resolve));
        }}
        overrides={baseStatus.overrides}
      />,
    );
    const drag = (label: string, value: number) =>
      fireEvent.change(screen.getByRole('slider', { name: label }), {
        target: { value: String(value) },
      });
    const answer = () => act(async () => answers.shift()?.(acceptedResponse('test')));

    for (const value of [90, 80, 70, 60]) drag(de.status.feed, value);
    drag(de.status.rapid, 50);
    expect(sent).toEqual([
      ['feed', 90],
      ['rapid', 50],
    ]);

    await answer();
    expect(sent.slice(2)).toEqual([['feed', 60]]);
    await answer();
    await answer();
    expect(sent).toHaveLength(3);

    drag(de.status.feed, 55);
    expect(sent.slice(3)).toEqual([['feed', 55]]);
  });

  it('SAFETY: lässt sich nicht bedienen, solange niemand weiß, wo sie stehen', () => {
    // Die Regler standen auf 0. Ein Tastendruck stellte den Vorschub von 100 auf 1 %.
    render(<OverrideControls disabled={false} onSet={() => Promise.reject()} overrides={null} />);

    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeDisabled();
    expect(screen.getAllByText(de.common.unknown)).toHaveLength(3);
  });
});
