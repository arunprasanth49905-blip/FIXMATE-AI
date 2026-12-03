import { formatName } from './utils';

export function greet(name, fallback = null) {
  const clean = name ?? fallback;
  if (clean == null) {
    return 'Guest';
  }
  try {
    return formatName(clean);
  } catch (err) {
    console.error(err);
    return 'Guest';
  }
}
