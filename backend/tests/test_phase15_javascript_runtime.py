"""Phase 15.8: JavaScript & TypeScript runtime flow tests (JS-W019..026, TS-W019..026)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run_js(src: str, lang: str = "TypeScript") -> list[str]:
    ext = "ts" if lang == "TypeScript" else "js"
    pf = ProjectFile(id=1, project_id=1, relative_path=f"src/app.{ext}", language=lang, size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_ts_and_js_runtime_rules_positive() -> None:
    src = """
async function saveAsync() { return 1; }

function tdzBug() {
  console.log(lateVar);
  const lateVar = 5;
  return lateVar;
}

function missingRet(x: number): number {
  if (x > 0) {
    return x;
  }
}

function deadCode(x: number) {
  return x + 1;
  const unreachable = 99;
}

function dropPromise() {
  saveAsync();
}

function deadBranch() {
  const ready = false;
  if (ready) {
    return 1;
  }
  const obj = null;
  return obj.name;
}

function loopVar() {
  for (var i = 0; i < 3; i++) {
    setTimeout(() => console.log(i), 10);
  }
}

window.addEventListener('resize', () => {});
"""
    ts_rids = _run_js(src, "TypeScript")
    for code in ("019", "020", "021", "022", "023", "024", "025", "026"):
        assert f"TS-W{code}" in ts_rids, f"Missing TS-W{code} in {ts_rids}"

    js_src = src.replace(": number", "")
    js_rids = _run_js(js_src, "JavaScript")
    for code in ("019", "020", "021", "022", "023", "024", "025", "026"):
        assert f"JS-W{code}" in js_rids, f"Missing JS-W{code} in {js_rids}"


def test_ts_narrowing_and_clean_lifecycle_negative() -> None:
    clean = """
async function saveAsync(): Promise<number> { return 1; }

function safeFn(x: number): number {
  const ready = true;
  if (ready) {
    return x + 1;
  }
  return 0;
}

function voidLogger(msg: string): void {
  if (!msg) return;
  console.log(msg);
}

function safeNullable(obj: { name: string } | null): string {
  const local = null;
  if (local) {
    return String(local);
  }
  return obj?.name ?? '';
}

async function runClean() {
  await saveAsync();
}

const onResize = () => {};
window.addEventListener('resize', onResize);
window.removeEventListener('resize', onResize);
for (let i = 0; i < 3; i++) {
  setTimeout(() => console.log(i), 10);
}
"""
    rids = _run_js(clean, "TypeScript")
    for code in ("019", "020", "021", "022", "023", "024", "025", "026"):
        assert f"TS-W{code}" not in rids, f"Unexpected TS-W{code} in {rids}"
