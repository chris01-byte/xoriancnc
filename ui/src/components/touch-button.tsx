import { forwardRef } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';

interface TouchButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode;
  tone?: 'default' | 'primary' | 'danger';
}

/** Einheitlicher, mindestens 48 px großer Bedienknopf für Touch und Maus. */
export const TouchButton = forwardRef<HTMLButtonElement, TouchButtonProps>(function TouchButton(
  { children, className, tone = 'default', type = 'button', ...props },
  ref,
) {
  const classes = ['touch-button', `touch-button--${tone}`, className].filter(Boolean).join(' ');

  return (
    <button className={classes} ref={ref} type={type} {...props}>
      {children}
    </button>
  );
});
