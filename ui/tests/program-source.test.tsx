import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ProgramSource } from '../src/views/program-view';

describe('ProgramSource', () => {
  it('markiert ausschließlich die aktuelle Service-Zeile', () => {
    render(<ProgramSource activeLine={2} source={'G0 X0\nG1 X10 F100\nM2'} />);

    expect(screen.getByText('G0 X0').closest('li')).not.toHaveClass('program-source__line--active');
    expect(screen.getByText('G1 X10 F100').closest('li')).toHaveClass(
      'program-source__line--active',
    );
    expect(screen.getByText('M2').closest('li')).not.toHaveClass('program-source__line--active');
  });
});
