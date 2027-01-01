"""Translate the CDL thermostat into the JavaScript that the edge runs. HeatingThermostat.mo is the source; heating_thermostat.cdl.js is made here and never edited.

    HeatingThermostat.mo  --modelica-json-->  CXF (JSON-LD)  --Normal Framework obc-->  JavaScript  --this script-->  one file

    git clone https://github.com/lbl-srg/modelica-json          (commit in MODELICA_JSON, then npm install)
    git clone https://github.com/normalframework/obc            (commit in OBC, then npx pnpm@9 install --frozen-lockfile)
    python translate_cdl.py --modelica-json DIR --obc DIR --libraries DIR [--check]

--libraries is the folder that holds Buildings 13.0.1. --check writes nothing and fails when the committed file is not what the tools make.
The tools run where a person develops. Neither the twin server nor the edge device needs them.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "demystifying-modelica-boptest-cdl" / "labs" / "tutorial02" / "models" / "HeatingThermostat.mo"
TARGET = HERE / "heating_thermostat.cdl.js"
MODELICA_JSON, OBC = "9f6ec3daa095189ba5f1b1860a07bb40ec68990a", "28d8338d781806f4205e3566825f2d6a33e71dfb"
# What each library block remembers between two calls. A block that is not here stops the translation: its memory would be lost without a word.
MEMORY = {"Buildings/Controls/OBC/CDL/Reals/Subtract": None, "Buildings/Controls/OBC/CDL/Reals/Hysteresis": "pre_y_start"}
LICENSE = """// The code of the blocks and of the sequence below was made by obc, https://github.com/normalframework/obc :
// Copyright (c) 2024-2026 Normal Software, Inc.
// Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that the
// above copyright notice and this permission notice appear in all copies. THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL
// WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE
// LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
// WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS
// SOFTWARE."""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def fingerprint(path: Path = SOURCE) -> str:
    """Of the .mo file, the same with either kind of line end."""
    return hashlib.sha256(read(path).encode()).hexdigest()


def commit(folder: Path) -> str:
    return subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def call(command: list[str], folder: Path, **env: str) -> None:
    done = subprocess.run(command, cwd=folder, env={**os.environ, **env}, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise SystemExit(f"FAIL: {' '.join(command[:3])}\n{(done.stdout + done.stderr)[-3000:]}")


def bundle(code: str, library: Path, tools: str) -> str:
    """One file without imports of its own, for Node and for a browser. The code of obc is in it as it is."""
    blocks = list(dict.fromkeys(re.findall(r'require\("\./([^"]+)"\)', code)))
    if unknown := [b for b in blocks if b not in MEMORY]:
        raise SystemExit(f"FAIL: nobody has looked yet at what these blocks remember: {', '.join(unknown)}. Read them, add them to MEMORY and test them")
    named = dict(re.findall(r'const (\w+) = require\("\./([^"]+)"\)', code))
    made = re.findall(r"const (\w+)Fn = (\w+)\(", code)  # in the order in which the sequence makes them
    order = [name for name, block in made if MEMORY[named[block]]]
    parts = {**{b: read(library / f"{b}.js") for b in blocks}, "sequence": code.strip()}
    files = "".join(f"    {name!r}: function (module, require) {{\n{text}\n    }},\n" for name, text in parts.items())
    remembers = ", ".join(f"{b!r}: {MEMORY[b]!r}" for b in blocks if MEMORY[b])
    return f"""// MADE BY controller/translate_cdl.py. DO NOT EDIT. The source is HeatingThermostat.mo of Lesson 2; change that and translate again.
// source sha256: {fingerprint()}
// {tools}
{LICENSE}
'use strict';

(function (root, factory) {{
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.HeatingThermostatCdl = api;
}})(typeof globalThis !== 'undefined' ? globalThis : this, function () {{
  const files = {{
{files}  }};
  const ORDER = {order!r}; // the blocks with a memory, as the sequence makes them
  const REMEMBERS = {{ {remembers} }};

  /** One step: what the blocks remembered before (true or false by name, or nothing at the very first) and the inputs in, outputs and memory out. */
  function run(memory, inputs) {{
    const next = {{}};
    let at = 0;
    const load = (name) => {{
      const module = {{ exports: {{}} }};
      files[name](module, (path) => load(path.slice(2)));
      const make = module.exports;
      if (!REMEMBERS[name]) return make;
      return (given) => {{
        const mine = ORDER[at++];
        const step = make(typeof memory[mine] === 'boolean' ? {{ ...given, [REMEMBERS[name]]: memory[mine] }} : given);
        return (u) => {{ const out = step(u); next[mine] = out.y; return out; }};
      }};
    }};
    return {{ outputs: load('sequence')()(inputs), memory: next }};
  }}

  return {{ run, blocks: ORDER }};
}});
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--modelica-json", "--obc", "--libraries"):
        ap.add_argument(name, type=Path, required=True)
    ap.add_argument("--check", action="store_true", help="compare only")
    a = ap.parse_args()
    found = {"modelica-json": commit(a.modelica_json), "obc": commit(a.obc)}
    for (name, got), want in zip(found.items(), (MODELICA_JSON, OBC)):
        if not got.startswith(want):
            raise SystemExit(f"FAIL: {name} is at {got[:12]} and the tested one is {want[:12]}. Check that out, or change it in this script and run every test")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        (work / SOURCE.name).write_text(read(SOURCE) + "\n", encoding="utf-8", newline="\n")
        call(["node", "app.js", "-i", str(work / SOURCE.name), "-o", "cxf", "-d", str(work / "cxf")], a.modelica_json.resolve(), MODELICAPATH=str(a.libraries.resolve()))
        cxf = next((work / "cxf").rglob("HeatingThermostat.jsonld"), None)
        if cxf is None:
            raise SystemExit("FAIL: modelica-json made no CXF file")
        call(["node", "node_modules/tsx/dist/cli.mjs", "src/index.ts", "translate", "-i", str(cxf), "-o", str(work / "js")], a.obc.resolve())
        text = bundle(read(work / "js" / "HeatingThermostat.js"), a.obc / "standard", f"modelica-json {found['modelica-json'][:12]}, Buildings 13.0.1, obc {found['obc'][:12]}")
    if a.check:
        if not TARGET.is_file() or read(TARGET) != text.strip():
            raise SystemExit(f"FAIL: {TARGET.name} is not what the tools make of {SOURCE.name}")
        print(f"OK: {TARGET.name} is what the tools make of {SOURCE.name}")
        return
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.name}")


if __name__ == "__main__":
    sys.exit(main())
