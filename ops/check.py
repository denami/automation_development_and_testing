import json, yaml, subprocess
from pathlib import Path

for p in [
    *Path("ops").glob("*.yaml"),
    *Path(".github/workflows").glob("*.yml"),

]:
    list(yaml.safe_load_all(p.read_text()))
list(yaml.safe_load_all(subprocess.check_output(["helm","template","credit","chart"])))
board = yaml.safe_load(Path("ops/dashboard.yaml").read_text())
assert len(json.loads(board["data"]["credit.json"])["panels"]) == 11
import hcl2

for p in Path("infra").rglob("*.tf"):
    with open(p) as f:
        hcl2.load(f)
print("YAML, dashboard JSON and HCL parsed")
