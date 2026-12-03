import { fromB } from './cycle_b';
export function fromA(): number { return fromB(); }
