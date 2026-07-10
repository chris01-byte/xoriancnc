import { useSyncExternalStore } from 'react';

import type { MachineStore } from './machine-store';

export function useMachineStore(store: MachineStore) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
}
