"""Phase 15.8: Framework runtime lifecycle tests (FWRT001-FWRT006)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run(src: str, lang: str = "Python") -> list[str]:
    ext = "py" if lang == "Python" else "tsx"
    pf = ProjectFile(id=1, project_id=1, relative_path=f"src/fw.{ext}", language=lang, size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_framework_runtime_positive() -> None:
    react_bad = """
import { useEffect, useState } from 'react';
export function Comp() {
  const [val, setVal] = useState(0);
  useEffect(() => {
    window.addEventListener('click', () => {});
  }, []);
  useEffect(() => {
    (async () => {
      const r = await fetch('/api/x');
      setVal(1);
    })();
  }, []);
  return val;
}
"""
    react_rids = _run(react_bad, "TypeScript")
    assert "FWRT001" in react_rids

    react_async = """
import { useEffect, useState } from 'react';
export function AsyncComp() {
  const [val, setVal] = useState(0);
  useEffect(async () => {
    await Promise.resolve();
    setVal(1);
  }, []);
  return val;
}
"""
    assert "FWRT002" in _run(react_async, "TypeScript")

    py_bad = """
from fastapi import Depends
from flask import Flask, g
from django.db import transaction
from sqlalchemy.ext.asyncio import AsyncSession

def get_file():
    f = open("x.txt", "r")
    yield f

app = Flask(__name__)
@app.teardown_appcontext
def bad_teardown(exc):
    db = g.get("db")

def django_bad():
    with transaction.atomic():
        try:
            pass
        except Exception:
            x = 1

async def sqla_bad(maker):
    with AsyncSession(maker) as s:
        return s
"""
    py_rids = _run(py_bad, "Python")
    for code in ("FWRT003", "FWRT004", "FWRT005", "FWRT006"):
        assert code in py_rids, f"Expected {code} in {py_rids}"


def test_framework_runtime_negative() -> None:
    react_clean = """
import { useEffect, useState } from 'react';
export function Comp() {
  const [val, setVal] = useState(0);
  useEffect(() => {
    const fn = () => {};
    window.addEventListener('click', fn);
    return () => window.removeEventListener('click', fn);
  }, []);
  useEffect(async () => {
    let active = true;
    await Promise.resolve();
    if (active) setVal(1);
  }, []);
  return val;
}
"""
    rids = _run(react_clean, "TypeScript")
    assert "FWRT001" not in rids
    assert "FWRT002" not in rids

    py_clean = """
from fastapi import Depends
from flask import Flask, g
from django.db import transaction
from sqlalchemy.ext.asyncio import AsyncSession

def get_file():
    f = open("x.txt", "r")
    try:
        yield f
    finally:
        f.close()

app = Flask(__name__)
@app.teardown_appcontext
def good_teardown(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def django_good():
    with transaction.atomic():
        pass

async def sqla_good(maker):
    async with AsyncSession(maker) as s:
        return s
"""
    py_rids = _run(py_clean, "Python")
    for code in ("FWRT003", "FWRT004", "FWRT005", "FWRT006"):
        assert code not in py_rids
