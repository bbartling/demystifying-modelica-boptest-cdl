"""Build the Lesson 05 Unity viewer for the browser (WebGL), headless, then check the output.

Usage:  python build_webgl.py [--out DIR] [--nographics] [--timeout MIN]

Runs Unity in batch mode (no editor window):
  Unity.exe -batchmode -quit -projectPath UnityViewer -buildTarget WebGL
            -executeMethod EPViewer.EditorTools.WebGLBuilder.BuildWebGL -outDir webgl -logFile results/unity_webgl.log
WebGLBuilder rebuilds the Viewer scene, sets Gzip compression, Decompression Fallback off and Data Caching on,
and writes webgl/index.html, webgl/Build/, webgl/TemplateData/ and webgl/StreamingAssets/.
Serve it with flask_app.py (a plain file server will not send the Content-Encoding: gzip header Unity needs).

-nographics is off by default: a URP WebGL build made without a graphics device can strip shader variants
and load as an empty sky. Pass --nographics on a machine with no GPU at all.
Needs a Unity editor with the Web Build Support module (lesson05_paths.find_unity_webgl) and the
exported data from run_all.py. Close the project in the Unity Editor first (one editor per project).
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

from lesson05_paths import ROOT, STREAMING, UNITY_PROJECT, WEBGL_DIR, find_unity_webgl


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(WEBGL_DIR), help="output folder (default labs/tutorial05/webgl)")
    ap.add_argument("--nographics", action="store_true", help="pass -nographics to Unity (see the note above)")
    ap.add_argument("--timeout", type=float, default=60, help="minutes to wait for Unity (first builds are slow)")
    args = ap.parse_args()

    for name in ("geometry.json", "results_meta.json"):
        if not (STREAMING / name).exists():
            raise SystemExit(f"{STREAMING / name} is missing. Run run_all.py first.")
    out = Path(args.out).resolve()
    log = ROOT / "results" / "unity_webgl.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    unity = find_unity_webgl()
    cmd = [str(unity), "-batchmode", "-quit", "-projectPath", str(UNITY_PROJECT), "-buildTarget", "WebGL",
           "-executeMethod", "EPViewer.EditorTools.WebGLBuilder.BuildWebGL", "-outDir", str(out), "-logFile", str(log)]
    if args.nographics:
        cmd.insert(2, "-nographics")
    print("Unity:", unity)
    print("Command:", subprocess.list2cmdline(cmd), flush=True)
    t0 = time.time()
    try:
        code = subprocess.run(cmd, timeout=args.timeout * 60).returncode
    except subprocess.TimeoutExpired:
        raise SystemExit(f"FAIL: Unity did not finish in {args.timeout:.0f} min, see {log}")
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    lines = text.splitlines()
    errors = [line for line in lines if "error CS" in line]
    for line in lines:
        if "[EPViewer]" in line and "Debug" not in line:
            print(" ", line.strip())
    if errors:
        print("\n".join(errors[:20]))
        raise SystemExit(f"FAIL: {len(errors)} C# compile errors, see {log}")
    wasm = sorted((out / "Build").glob("*.wasm*")) if (out / "Build").is_dir() else []
    if code != 0 or not (out / "index.html").exists() or not wasm:
        print("\n".join(lines[-40:]))
        raise SystemExit(f"FAIL: Unity exit code {code}; index.html or Build/*.wasm* missing in {out}; see {log}")
    files = [p for p in out.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files) / 2**20
    gz = sorted(p.name for p in (out / "Build").iterdir() if p.suffix in (".gz", ".br", ".unityweb"))
    print(f"Build files: {', '.join(p.name for p in sorted((out / 'Build').iterdir()))}")
    print(f"PASS: WebGL build in {out} ({len(files)} files, {size:.1f} MiB, "
          f"{'compressed: ' + ', '.join(gz) if gz else 'uncompressed'}) in {time.time() - t0:.0f} s")
    print(f"Serve it:  {Path(sys.executable).name} flask_app.py  then open http://127.0.0.1:5005/")


if __name__ == "__main__":
    main()
