import { UnusedType } from './types';

export function runTask(fn: () => void): void {
  try {
    fn();
  } catch {}
}
