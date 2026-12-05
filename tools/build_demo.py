"""Bundle the eon package sources into docs/eon_bundle.json for the browser demo.
The demo runs these exact files; nothing is rewritten."""
import json, os
root = os.path.join(os.path.dirname(__file__), "..")
pkg = os.path.join(root, "eon")
files = {f: open(os.path.join(pkg, f), encoding="utf-8").read() for f in sorted(os.listdir(pkg)) if f.endswith(".py")}
json.dump(files, open(os.path.join(root, "docs", "eon_bundle.json"), "w"), sort_keys=True)
print("bundled", len(files), "files")
