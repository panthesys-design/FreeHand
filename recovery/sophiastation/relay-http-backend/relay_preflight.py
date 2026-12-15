"""Read-only local relay capability probe, no secrets or source contents."""
import hashlib, importlib.util, json, os, pathlib, subprocess, sys
base=pathlib.Path(__file__).resolve().parent
def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()
def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))
def probe():
    cfg=read(base/"machine.json")
    free=pathlib.Path(cfg["freehand_root"])
    ready=all(p.is_file() for p in (base/"server.py",base/"client.py",base/"relay_worker.py",free/"src/freehand/runtime/agent.py",pathlib.Path(cfg["git_bash_dir"])/"bash.exe")) and importlib.util.find_spec("mcp") is not None
    recipes=[]
    for p in sorted((base/"recipes").glob("*.json")):
        r=read(p)
        try:
            inputs=[(free/s["runtime_relative"] if "runtime_relative" in s else pathlib.Path(s["source"]),s["sha256"]) for s in r["sources"]]
            if r.get("trusted_script"):
                s=r["trusted_script"];inputs.append((base/s["file"],s["sha256"]))
            verified=all(f.is_file() and digest(f)==h.lower() for f,h in inputs)
        except (OSError,KeyError,ValueError):
            verified=False
        recipes.append({"id":r["id"],"inputs_verified":verified,"recipe_sha256":digest(p)})
    # Windows process and listener metadata only. Invoke normal read-only cmdlets,
    # never alter execution policy or expose process command lines.
    ps=r'''
$ErrorActionPreference='Stop'
$b=Join-Path $HOME 'Brainworks-Freehand-Relay-HTTP'
$workers=@(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {$_.CommandLine -match 'relay_worker\.py' -and $_.CommandLine -match 'Brainworks-Freehand-Relay-(Plugin|HTTP)'})
$ls=@(Get-NetTCPConnection -LocalPort 18769 -State Listen -ErrorAction SilentlyContinue)
$listener='none'
if($ls.Count){$listener='unknown';foreach($l in $ls){$p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$l.OwningProcess) -ErrorAction SilentlyContinue;if($p.CommandLine -match 'server\.py.*--http' -and $l.LocalAddress -eq '127.0.0.1' -and ($p.CommandLine -like "*$b*" -or $p.ExecutablePath -like "*$b*")){$listener='relay'}else{$listener='other';break}}}
@{listener=$listener;active_worker_processes=$workers.Count}|ConvertTo-Json -Compress
'''
    state=json.loads(subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps],capture_output=True,text=True,check=True,timeout=20).stdout)
    return {"schema":"freehand-preflight-v1","device":os.environ.get("COMPUTERNAME"),"backend_ready":ready,"port":18769,"recipes":recipes,**state}
if __name__=="__main__":
    try: print(json.dumps(probe(),separators=(",",":")))
    except Exception as e:
        print(json.dumps({"schema":"freehand-preflight-v1","device":os.environ.get("COMPUTERNAME"),"backend_ready":False,"reason":"preflight_failed","error_type":type(e).__name__,"recipes":[]}))
        sys.exit(1)
