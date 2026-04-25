"""Quick triage: inventory how recipe JSONs store image_path."""
import json
import glob
from pathlib import Path

files = sorted(glob.glob(
    "data/generated_recipes/100-recettes-airfryer-minceur-igbas-V2/*/JSON/*.json"
))
print(f"Total JSON files: {len(files)}")
backslash, forward, none = [], [], []
for fp in files:
    raw = json.loads(Path(fp).read_text(encoding="utf-8"))
    ip = raw.get("image_path")
    if not ip:
        none.append(fp)
    elif "\\" in ip:
        backslash.append(ip)
    else:
        forward.append(ip)

print(f"  image_path None         : {len(none)}")
print(f"  contains backslashes    : {len(backslash)}")
print(f"  forward slashes only    : {len(forward)}")
print()
print("first 3 backslash paths:")
for p in backslash[:3]:
    print(f"  {p}")
print("first 3 forward paths:")
for p in forward[:3]:
    print(f"  {p}")
print()
# Check existence relative to cwd (Windows host)
print("Sample existence checks (Windows):")
for p in (forward[:2] + backslash[:2]):
    print(f"  exists={Path(p).exists()}  {p}")
