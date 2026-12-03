export function matchPatterns(input) {
  const quotes = /['"`(]/g;
  const eq = /a == b/;
  return quotes.test(input) || eq.test(input);
}
