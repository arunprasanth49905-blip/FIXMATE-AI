import unusedHelper from './helper';

export function safeCall(fn) {
  try {
    return fn();
  } catch (err) {}
}
