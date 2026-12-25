import { useRemainingStops } from '../state/remaining-stops';
import { StopButton } from './stop-button';

interface RemainingStopsProps {
  onStop: () => void;
}

/**
 * „Stopp“ von einer Tafel oder aus einem Dialog, die eben von selbst verschwunden sind.
 *
 * SAFETY: A hand may still be on its way to it. It stays visible as long as it works: An invisible
 * one aborted the program of somebody who only wanted to scroll.
 */
export function RemainingStops({ onStop }: RemainingStopsProps) {
  return useRemainingStops().map(({ id, label, style }) => (
    <StopButton className="remaining-stop" key={id} onStop={onStop} style={style} tabIndex={-1}>
      {label}
    </StopButton>
  ));
}
