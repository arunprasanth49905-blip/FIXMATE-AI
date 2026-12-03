export interface CalcOptions { scale?: number; }
export function addTwo(a: number, b: number): number {
  return a + b;
}
export function sumRest(...nums: number[]): number {
  return nums.reduce((acc, x) => acc + x, 0);
}
export default addTwo;
