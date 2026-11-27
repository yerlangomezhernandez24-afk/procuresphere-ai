"""Create an offline release source archive from an explicit publication allowlist."""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
TOP = {".gitignore","LICENSE","README.md","README.en.md","CHANGELOG.md","SECURITY.md","CONTRIBUTING.md",
       "THIRD_PARTY_NOTICES.md","PUBLICATION_MANIFEST.md"}
DOCS = {"CASE_STUDY_PROCURESPHERE_AI.md","ARCHITECTURE_FINAL.md","SECURITY_AND_LIMITATIONS.md",
        "DEPLOYMENT_AND_RECOVERY.md","DEMO_RECRUITER_PROCURESPHERE_AI.md","FINAL_TECHNICAL_REPORT.md",
        "PRODUCT_CAPABILITY_MATRIX.md","RELEASE_READINESS.md"}
EXCLUDED = {".venv","node_modules",".runtime","dist","test-results","playwright-report","__pycache__",".pytest_cache","backup"}


def qualifies(path):
    root, *rest = path.split("/")
    suffix = Path(path).suffix.lower()
    if root in TOP and not rest:
        return True
    if not rest or set(rest)&EXCLUDED or suffix in {".dump",".db",".sqlite3",".dpapi",".log",".zip",".pyc",".gguf"}:
        return False
    if any(piece.startswith(".env") for piece in rest):
        return False
    if root in {"backend","frontend","scripts",".github"}:
        return True
    if root!="docs":
        return False
    return (
        (len(rest)==1 and rest[0] in DOCS)
        or path in {"docs/product/FINAL_CAPABILITY_MATRIX.md","docs/security/THREAT_MODEL.md",
                    "docs/security/SECURITY_RISK_REGISTER.md","docs/security/LICENSE_COMPLIANCE_REPORT.md",
                    "docs/security/AUTHORIZATION_MATRIX.md","docs/security/sbom.cdx.json"}
        or path.startswith(("docs/testing/PHASE_7_", "docs/testing/evidence-phase7/"))
    )


def sensitive_values():
    profile=Path(os.environ["LOCALAPPDATA"])/"ProcureSphereAI"
    regular=profile/"pg.json"
    safe=[]
    if regular.is_file():
        data=json.loads(regular.read_text(encoding="utf-8-sig"))
        safe.extend(data[key] for key in ("owner_password","app_password"))
    paths=[profile/"demo-accounts.json",*profile.glob("integration/*/accounts.json")]
    dedicated = os.environ.get("PROCURE_POSTGRES_HOME")
    if dedicated and Path(dedicated).resolve() != profile.resolve():
        alternate = Path(dedicated)
        config = alternate / "pg.json"
        if config.is_file():
            data = json.loads(config.read_text(encoding="utf-8-sig"))
            safe.extend(data[key] for key in ("owner_password", "app_password"))
        paths.extend([alternate / "demo-accounts.json", *alternate.glob("integration/*/accounts.json")])
    for path in paths:
        if path.is_file():
            records=json.loads(path.read_text(encoding="utf-8-sig"))
            safe.extend(row["password"] for row in records.values())
    return [value.encode() for value in set(safe) if len(value)>=16]


def scan(name, content, known):
    if any(token in content for token in known):
        raise ValueError(f"Se encontró una credencial local conocida en {name}.")
    sensitive=(
        b"-----BEGIN "+b"PRIVATE KEY-----",
        b"-----BEGIN "+b"RSA PRIVATE KEY-----",
        b"-----BEGIN "+b"OPENSSH PRIVATE KEY-----",
        b"-----BEGIN "+b"EC PRIVATE KEY-----",
    )
    if any(fragment in content for fragment in sensitive) or re.search(rb"gh[pousr]_[A-Za-z0-9]{30,}|AKIA[A-Z0-9]{16}",content):
        raise ValueError(f"Se encontró un patrón de credencial en {name}.")
    if name.endswith((".md",".yml",".json",".ps1",".py",".ts",".tsx")) and re.search(
        rb"(?i)C:[\\/]Users[\\/](?!example[\\/])[a-z0-9_.-]+[\\/]",content
    ):
        raise ValueError(f"Se encontró una ruta personal en {name}.")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("destination",type=Path)
    parser.add_argument("--stage-only",action="store_true")
    args=parser.parse_args()
    dest=args.destination.resolve()
    if not dest.is_relative_to((ROOT/".runtime").resolve()):
        raise ValueError("El destino de sellado debe estar bajo .runtime.")
    dest.mkdir(parents=True,exist_ok=False)
    files=dest/"source"
    files.mkdir()
    listed=subprocess.check_output(["git","ls-files","-z","--cached","--others","--exclude-standard"],cwd=ROOT).decode().split("\0")
    sources=sorted({name for name in listed if qualifies(name)})
    if "backend/app/main.py" not in sources or "frontend/package-lock.json" not in sources:
        raise ValueError("La selección no contiene el código y el lock.")
    known=sensitive_values()
    entries=[]
    for name in sources:
        source=(ROOT/name).resolve()
        assert source.is_relative_to(ROOT) and source.is_file()
        content=source.read_bytes()
        scan(name,content,known)
        item=files/name
        item.parent.mkdir(parents=True,exist_ok=True)
        item.write_bytes(content)
        entries.append({"path":name,"bytes":len(content),"sha256":hashlib.sha256(content).hexdigest()})
    version=json.loads((ROOT/"frontend/package.json").read_text())["version"]
    manifest={"version":version,"files":len(entries),"bytes":sum(entry["bytes"] for entry in entries),"entries":entries}
    metadata=json.dumps(manifest,ensure_ascii=False,indent=2).encode()+b"\n"
    (dest/"release-manifest.json").write_bytes(metadata)
    if args.stage_only:
        print(json.dumps({k:v for k,v in manifest.items() if k!="entries"}))
        return
    archive=dest/f"ProcureSphere-AI-{version}-source.zip"
    with ZipFile(archive,"w") as zipped:
        for name in [*sources,"release-manifest.json"]:
            raw=metadata if name=="release-manifest.json" else (files/name).read_bytes()
            info=ZipInfo(name,date_time=(1980,1,1,0,0,0))
            zipped.writestr(info,raw,compress_type=ZIP_DEFLATED,compresslevel=6)
    with ZipFile(archive) as verify:
        assert verify.testzip() is None
        assert set(verify.namelist()) == {*sources, "release-manifest.json"}
        assert all(hashlib.sha256(verify.read(entry["path"])).hexdigest()==entry["sha256"] for entry in entries)
    result={"archive":archive.name,"sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),
            "manifest_sha256":hashlib.sha256(metadata).hexdigest(),"package_bytes":archive.stat().st_size,
            **{key:value for key,value in manifest.items() if key!="entries"}}
    (dest/"seal.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result))


if __name__=="__main__":
    main()
