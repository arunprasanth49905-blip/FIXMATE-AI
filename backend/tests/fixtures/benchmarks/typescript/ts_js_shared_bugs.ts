export function badTs(input: string): unknown {
  var x = 1;
  if (x == 2) {
    return eval(input);
  }
  return x;
}
