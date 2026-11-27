"""Normalize npm's CycloneDX inventory and locked Python metadata into a release SBOM."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]


def python_components():
    installed = json.loads(subprocess.check_output([sys.executable,"-X","utf8","-m","pip","inspect","--local"]))["installed"]
    metadata = {canonicalize_name(item["metadata"]["name"]): item["metadata"] for item in installed}
    pins = {}
    for line in (ROOT/"backend/requirements.lock").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            expectation = Requirement(line)
            if not expectation.marker or expectation.marker.evaluate({"extra":""}):
                pin = next(iter(expectation.specifier))
                assert pin.operator == "=="
                pins[canonicalize_name(expectation.name)] = pin.version
    keys = {name:f"pkg:pypi/{name}@{version}" for name,version in pins.items()}
    components, links = [], []
    for name, version in sorted(pins.items()):
        package = metadata[name]
        assert package["version"]==version
        component={"type":"library","name":name,"version":version,"purl":keys[name],"bom-ref":keys[name]}
        expression=package.get("license_expression")
        raw_license=package.get("license")
        classifiers=[entry.split(" :: ")[-1] for entry in package.get("classifier",[]) if entry.startswith("License ::")]
        if expression and re.fullmatch(r"[A-Za-z0-9 .+()-]+",expression):
            component["licenses"]=[{"expression":expression}]
        elif classifiers:
            component["licenses"]=[{"license":{"name":entry}} for entry in sorted(set(classifiers))]
        elif raw_license and len(raw_license)<85 and raw_license!="UNKNOWN" and not any(c in raw_license for c in "\r\n"):
            component["licenses"]=[{"license":{"name":raw_license}}]
        components.append(component)
        refs=[]
        for raw in package.get("requires_dist",[]):
            req=Requirement(raw)
            key=keys.get(canonicalize_name(req.name))
            if key and (not req.marker or req.marker.evaluate({"extra":""})):
                refs.append(key)
        links.append({"ref":keys[name],"dependsOn":sorted(set(refs))})
    direct=[]
    for line in (ROOT/"backend/requirements.in").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            req=Requirement(line)
            if canonicalize_name(req.name) in keys:
                direct.append(keys[canonicalize_name(req.name)])
    return components,links,sorted(set(direct))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("npm",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    node=json.loads(args.npm.read_text(encoding="utf-8-sig"))
    assert node["bomFormat"]=="CycloneDX"
    py,links,roots=python_components()
    shell=node["metadata"]["component"]
    version=shell["version"]
    ref="pkg:generic/procuresphere-ai@"+version
    server="pkg:generic/postgresql@17.12"
    components=[*node["components"],shell,*py,
                {"type":"platform","name":"PostgreSQL","version":"17.12","bom-ref":server,
                 "purl":server,"licenses":[{"license":{"id":"PostgreSQL"}}]}]
    dep_index={}
    for row in [*links,*node.get("dependencies",[]),{"ref":ref,"dependsOn":[shell["bom-ref"],server,*roots]}]:
        dep_index.setdefault(row["ref"],set()).update(row.get("dependsOn",[]))
    references={row["bom-ref"] for row in components}|{ref}
    assert len(references)==len(components)+1
    assert all(item in references and deps<=references for item,deps in dep_index.items())
    document={"bomFormat":"CycloneDX","specVersion":"1.6","version":1,
              "$schema":"http://cyclonedx.org/schema/bom-1.6.schema.json",
              "metadata":{"component":{"type":"application","name":"ProcureSphere AI","version":version,"bom-ref":ref,"purl":ref}},
              "components":sorted(components,key=lambda row: row["bom-ref"]),
              "dependencies":[{"ref":item,"dependsOn":sorted(deps)} for item,deps in sorted(dep_index.items())]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(document,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"python":len(py),"npm":len(node["components"]),"platforms":1,"edges":len(dep_index),
                      "components_missing_license":sum("licenses" not in item for item in components)}))


if __name__=="__main__":
    main()
