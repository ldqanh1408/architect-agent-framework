#!/usr/bin/env python3
from pathlib import Path
import argparse, datetime, hashlib, os, subprocess, sys, tempfile, yaml
def atomic_yaml(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent); os.close(fd); tmp=Path(name)
    try: tmp.write_text(yaml.safe_dump(data,sort_keys=False),encoding="utf-8",newline="\n"); os.replace(tmp,path)
    finally:
        if tmp.exists(): tmp.unlink()
def digest(root):
    h=hashlib.sha256()
    for p in sorted(x for x in root.rglob("*") if x.is_file()): h.update(p.relative_to(root).as_posix().encode()); h.update(p.read_bytes())
    return h.hexdigest()
def main():
    # package_dir is explicit because this script is shared by the whole catalog:
    # it can no longer find the contract relative to its own location.
    ap=argparse.ArgumentParser(); ap.add_argument("package_dir",type=Path); ap.add_argument("output_root",type=Path); ap.add_argument("state_file",type=Path); args=ap.parse_args(); package=args.package_dir.resolve(); root=args.output_root.resolve(); state=args.state_file.resolve()
    current=yaml.safe_load(state.read_text(encoding="utf-8")) if state.exists() else {}
    current.update({"skill":package.name,"output_root":str(root),"state":"validating","next_allowed":False}); atomic_yaml(state,current)
    validator=Path(__file__).with_name("check_output_docs.py"); contract=package/"skill-contract.yml"; argv=[sys.executable,str(validator),str(root),"--contract",str(contract)]
    result=subprocess.run(argv,capture_output=True,text=True,encoding="utf-8",shell=False)
    evidence={"argv":argv,"exit_code":result.returncode,"validator":str(validator),"timestamp":datetime.datetime.now(datetime.timezone.utc).isoformat(),"output_digest":digest(root) if root.exists() else None,"diagnostics":(result.stdout+result.stderr).strip()}
    current["validator_evidence"]=[evidence]; current["state"]="complete" if result.returncode==0 else "resumable"; current["next_allowed"]=result.returncode==0; atomic_yaml(state,current)
    print(evidence["diagnostics"]); return result.returncode
if __name__=="__main__": raise SystemExit(main())
