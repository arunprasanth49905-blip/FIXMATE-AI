import type { User } from './models';

export interface Profile {
  id: number;
  label?: string;
}

export function getLabel(user: User | null): string {
  const val: unknown = user?.name;
  if (typeof val === 'string') {
    return val;
  }
  return 'anonymous';
}
