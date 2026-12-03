import { fromA } from './cycle_a';
export function fromB(): number { return fromA ? 1 : 0; }
