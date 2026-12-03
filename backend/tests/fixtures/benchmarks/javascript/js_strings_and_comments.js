// eval('danger'); var old = 1; if (a == b) {} debugger; catch (e) {}
/* unclosed ( [ " in block comment */
export function describeRules() {
  const sample = "var x = 1; if (x == 2) { eval('1'); debugger; } catch (e) {}";
  const tpl = `unmatched ( in template and == comparison`;
  return sample + tpl;
}
