"""The pack javis.html-to-webcake: the skill that turns an HTML page into a Webcake .pke file.

    python tests/javis.html-to-webcake/test_html_to_webcake.py

No network, no Javis OS needed, but node is. It runs the tool tests (html_to_webcake.js, which came over from Javis OS
with the skill on 2026-12-31) and then the commands SKILL.md tells the model to run, on the example of the skill.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE.parents[1] / "packs" / "javis.html-to-webcake"
SKILL = PACK / "skills" / "html-to-webcake"
_fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{str(detail)[-600:]}]"))
    if not cond:
        _fails.append(name)


def node(*args):
    return subprocess.run(["node", *map(str, args)], cwd=SKILL, capture_output=True, text=True, encoding="utf-8",
                          timeout=120)


manifest = (PACK / "javis-pack.yaml").read_text(encoding="utf-8")
compat = re.search(r'app:\s*">=(\d+)\.(\d+)\.(\d+)"', manifest)
# 0.769.0 is the first app version that shipped this skill with exactly this text. Javis takes over an identical copy
# in a brain; an older copy would stay and the pack's would come in beside it as a second skill.
check("pack: only for apps that already have the same skill text",
      bool(compat) and tuple(int(x) for x in compat.groups()) >= (0, 769, 0))

r = node(HERE / "html_to_webcake.js")
print(r.stdout, end="")
check("the tool tests pass", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as tmp:
    spec, pke = Path(tmp) / "spec.json", Path(tmp) / "out.pke"
    r = node("tools/webcake-from-html.js", "examples/sample.html", spec)
    check("SKILL.md step 1: HTML to spec", r.returncode == 0 and spec.is_file(), r.stdout + r.stderr)
    r = node("tools/webcake-build.js", spec, pke)
    check("SKILL.md step 2: spec to .pke", r.returncode == 0 and pke.is_file() and pke.stat().st_size > 500,
          r.stdout + r.stderr)
    r = node("tools/webcake-lint.js", pke)
    check("SKILL.md step 3: the .pke passes its own check", r.returncode == 0, r.stdout + r.stderr)

if _fails:
    print(f"\nFAIL - {len(_fails)}: {_fails}")
    sys.exit(1)
print("\nOK - javis.html-to-webcake")
