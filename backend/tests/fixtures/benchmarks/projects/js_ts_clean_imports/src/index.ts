import type { CalcOptions } from '@utils/math';
import defaultAdd, { addTwo, sumRest } from './utils/math';
import { sumTwo } from './utils/barrel';
import * as mathNs from './utils/math';
import { Widget } from './components/Widget';
const legacy = require('./legacy');
export function main(opts: CalcOptions): number {
  const lazy = import('./utils/math');
  return defaultAdd(1, 2) + addTwo(3, 4) + sumTwo(5, 6) + sumRest(1, 2, 3) + mathNs.addTwo(1, 1) + (opts.scale ?? 0) + (Widget ? 1 : 0) + (lazy ? 0 : 0) + (legacy ? 0 : 0);
}
