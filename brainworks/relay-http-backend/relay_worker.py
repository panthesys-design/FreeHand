import json,os,sys,time,shutil,hashlib,threading,secrets,re
from pathlib import Path,PureWindowsPath
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import subprocess
BASE=Path(__file__).resolve().parent
if not (BASE/'machine.json').exists():raise SystemExit('MACHINE_CONFIG_MISSING: copy machine.example.json to machine.json next to relay_worker.py and set git_bash_dir and freehand_root')
CFG=json.loads((BASE/'machine.json').read_text(encoding='utf-8-sig'))
FREE=Path(CFG['freehand_root'])
GIT=Path(CFG['git_bash_dir'])
def write(p,obj):
 t=p.with_name(p.name+'.'+secrets.token_hex(6)+'.tmp')
 t.write_text(json.dumps(obj,indent=2,ensure_ascii=True),encoding='utf-8')
 os.replace(t,p)
def read(p):
 return json.loads(p.read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
# --- liveness shared by server.py: worker.json (pid + token), heartbeat (token + time), receipt.json ---
HEARTBEAT_S=5      # worker rewrites heartbeat this often
STALE_S=20         # heartbeat older than this = worker lost
START_GRACE_S=60   # a run folder with no worker.json this young is still starting
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)  # hidden console: children inherit it, so nothing pops up
NEW_GROUP=getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)
BREAKAWAY=0x01000000  # CREATE_BREAKAWAY_FROM_JOB (not exported by subprocess)
def pid_alive(pid):
 """True if the process exists and is still running (Windows: exit code STILL_ACTIVE; no signal sent)."""
 if os.name!='nt':
  try:os.kill(int(pid),0)
  except ProcessLookupError:return False
  except PermissionError:return True
  return True
 import ctypes
 from ctypes import wintypes
 k=ctypes.WinDLL('kernel32',use_last_error=True)
 k.OpenProcess.restype=wintypes.HANDLE;k.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
 k.GetExitCodeProcess.argtypes=(wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD));k.CloseHandle.argtypes=(wintypes.HANDLE,)
 h=k.OpenProcess(0x1000,False,int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
 if not h:return ctypes.get_last_error()==5  # access denied means it exists
 try:
  code=wintypes.DWORD()
  if not k.GetExitCodeProcess(h,ctypes.byref(code)):return True
  return code.value==259  # STILL_ACTIVE
 finally:k.CloseHandle(h)
def process_created_epoch(pid):
 """Windows only: creation time of pid as epoch seconds, or None when the process cannot be opened."""
 import ctypes
 from ctypes import wintypes
 class FT(ctypes.Structure):_fields_=[('lo',wintypes.DWORD),('hi',wintypes.DWORD)]
 k=ctypes.WinDLL('kernel32',use_last_error=True)
 k.OpenProcess.restype=wintypes.HANDLE;k.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
 k.GetProcessTimes.argtypes=(wintypes.HANDLE,ctypes.POINTER(FT),ctypes.POINTER(FT),ctypes.POINTER(FT),ctypes.POINTER(FT))
 k.CloseHandle.argtypes=(wintypes.HANDLE,)
 h=k.OpenProcess(0x1000,False,int(pid))
 if not h:return None
 try:
  c,e,ke,u=FT(),FT(),FT(),FT()
  if not k.GetProcessTimes(h,ctypes.byref(c),ctypes.byref(e),ctypes.byref(ke),ctypes.byref(u)):return None
  return ((c.hi<<32)|c.lo)/1e7-11644473600
 finally:k.CloseHandle(h)
def pid_is_worker(pid,started,created=None):
 """True while pid is still the worker: running, and the same process that wrote worker.json (pids get reused).
 created = the worker's own process creation time, recorded in worker.json. Without it, the process must not
 have been created after worker.json's start."""
 if not pid_alive(pid):return False
 if os.name!='nt':return True
 now=process_created_epoch(pid)
 if now is None:return True
 if created is not None:return abs(now-float(created))<1
 return now<=float(started)+2
def start_heartbeat(root,token):
 """Write root/heartbeat now and every HEARTBEAT_S seconds from a daemon thread. Returns (stop event, thread)."""
 stop=threading.Event()
 def beat():
  while not stop.wait(HEARTBEAT_S):
   try:write(root/'heartbeat',{'token':token,'time':time.time()})
   except OSError:pass
 try:write(root/'heartbeat',{'token':token,'time':time.time()})
 except OSError:pass
 th=threading.Thread(target=beat,daemon=True);th.start()
 return stop,th
def finish_heartbeat(root,token,stop,thread):
 """After receipt.json is written: stop beating and write a final heartbeat with finished true, so the server
 treats the receipt as final even if this process lingers. Writes nothing when there is no receipt."""
 stop.set();thread.join(HEARTBEAT_S+2)
 if not (root/'receipt.json').exists():return
 try:write(root/'heartbeat',{'token':token,'time':time.time(),'finished':True})
 except OSError:pass
def launch_detached(worker_script,root):
 """Run worker_script on root as a process the caller does not own: new group, hidden console, out of any job if allowed.
 Called by a short-lived launcher process, so the worker's parent is already gone when the server is killed.
 No DETACHED_PROCESS: a detached process gives every console child a new visible window."""
 cmd=[sys.executable,'-B',str(worker_script),str(root)]
 with (root/'worker.log').open('ab') as out:
  kw=dict(cwd=str(root),stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT)
  if os.name!='nt':
   subprocess.Popen(cmd,start_new_session=True,creationflags=NO_WINDOW,**kw);return
  last=None
  for flags in (NO_WINDOW|NEW_GROUP|BREAKAWAY,NO_WINDOW|NEW_GROUP):
   try:subprocess.Popen(cmd,creationflags=flags,**kw);return
   except OSError as e:last=e  # breakaway refused by a job object: retry without it
  raise last

# --- work recipes (kind "work"): shared by server.py (refusals) and the worker ---
DOM={'coding':('skill_usage','unit','regression'),'animation':('skill_usage','joint_geometry','vision_review','export'),'hearth':('skill_usage','source_identity','diagram_vision','qa','safety_review'),'character_plate':('skill_usage','files','canvas','background','pose_count')}
LIM={'max_turns':(10,4,40),'bash_timeout_s':(35,10,300),'decision_timeout_s':(300,60,900)}
SAFE=re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*')
JOBID=re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')
def limits(r):
 l=r.get('limits') or {};return {k:max(f,min(int(l.get(k,d)),c)) for k,(d,f,c) in LIM.items()}
def rel_bad(x,root):
 # None when x is a plain relative path (no drive, no backslash, no .. parts) that stays under root
 if not isinstance(x,str) or not x or '\\' in x or ':' in x or x.startswith('/') or any(t in ('','.','..') for t in x.split('/')):return 'is not a plain relative path'
 if any(t.endswith((' ','.')) or PureWindowsPath(t).is_reserved() for t in x.split('/')):return 'has a reserved name'
 try:(root/x).resolve().relative_to(root.resolve())
 except ValueError:return 'resolves outside its folder'
 return None
def toks(c):return {t.lower()[2:] if t.startswith('./') else t.lower() for t in re.split(r'[\s;&|<>()\'"=]+',c) if t}
def recipe_problem(r,base):
 """First reason this recipe must be refused (CODE: text), or None. Applies to every recipe."""
 W=base/'runs'/'_check'/'work';kind=r.get('kind','check');ts=r.get('trusted_script')
 if kind not in ('check','work'):return 'RECIPE_KIND_INVALID: kind must be "check" or "work"'
 if ('owner_review' in r or 'promote' in r) and (r.get('domain')!='character_plate' or kind!='work'):return 'PLATE_FIELDS_WRONG_DOMAIN: owner_review and promote need kind "work" and domain "character_plate"'
 if 'owner_review' in r and (not isinstance(r['owner_review'],list) or any(not isinstance(x,str) for x in r['owner_review'])):return 'PLATE_FIELDS_INVALID: owner_review must be a list of strings'
 if 'promote' in r and type(r['promote']) is not bool:return 'PLATE_FIELDS_INVALID: promote must be true or false'
 for i,s in enumerate(r.get('sources',[])):
  if not s.get('destination'):return 'UNSAFE_PATH: missing source destination'
  for k,root in (('destination',W),('relay_relative',base),('runtime_relative',FREE),('source',base)):
   if k in s and rel_bad(s[k],root):return f'UNSAFE_PATH: sources[{i}].{k} {rel_bad(s[k],root)}'
 if ts:
  for k,root in (('destination',W),('file',base)):
   if rel_bad(ts.get(k),root):return f'UNSAFE_PATH: trusted_script.{k} {rel_bad(ts.get(k),root)}'
 l=r.get('limits')
 if l is not None and (not isinstance(l,dict) or set(l)-set(LIM) or any(type(v) is not int or v<1 for v in l.values())):return 'LIMITS_INVALID: limits may hold only positive integers for '+', '.join(LIM)
 if 'done_when' in r and not isinstance(r['done_when'],str):return 'DONE_WHEN_INVALID: done_when must be a string'
 s=r.get('skill')
 if s is not None:
  if not isinstance(s,dict) or not isinstance(s.get('sha256'),str):return 'SKILL_INVALID: skill needs file and sha256'
  if rel_bad(s.get('file'),base):return f'UNSAFE_PATH: skill.file {rel_bad(s.get("file"),base)}'
  if not (base/s['file']).is_file():return 'SKILL_FILE_MISSING: '+s['file']
  if sha(base/s['file'])!=s['sha256'].lower():return 'SKILL_HASH_MISMATCH: '+s['file']
 if kind=='check':
  return 'CHECK_RECIPE_HAS_WORK_FIELDS: editable/checks need kind "work"' if 'editable' in r or 'checks' in r else None
 if not s:return 'WORK_SKILL_MISSING: a work recipe needs a pinned skill'
 if not r.get('done_when','').strip():return 'WORK_DONE_WHEN_MISSING: specify completion criteria'
 if not r.get('editable'):return 'EDITABLE_INVALID: a work recipe needs editable files'
 d=r.get('domain')
 if d not in DOM:return 'WORK_DOMAIN_MISSING: a work recipe needs domain '+'/'.join(DOM)
 cs=r.get('checks')
 if not isinstance(cs,list) or any(not isinstance(c,dict) or not isinstance(c.get('id'),str) or not isinstance(c.get('command'),str) or not c['command'].strip() for c in cs):return 'WORK_CHECKS_WRONG: checks must be a list of {id,command}'
 ids=[c['id'] for c in cs]
 if sorted(ids)!=sorted(DOM[d]):return f'WORK_CHECKS_WRONG: domain {d} needs exactly {list(DOM[d])}; missing {[i for i in DOM[d] if i not in ids]}; unexpected or repeated {sorted(set(i for i in ids if i not in DOM[d] or ids.count(i)>1))}'
 if not ts:return 'WORK_TRUSTED_SCRIPT_MISSING: a work recipe needs a trusted_script for its checks'
 ed=r.get('editable',[])
 if not isinstance(ed,list) or any(not isinstance(e,str) for e in ed):return 'EDITABLE_INVALID: editable must be a list of paths'
 off={ts['destination'].lower(),'verification.json'}.union(*(toks(c['command']) for c in cs))
 for e in ed:
  if not SAFE.fullmatch(e) or rel_bad(e,W):return f'UNSAFE_PATH: editable {e!r} is not a plain relative path of letters, digits, _ . - and /'
  if e.lower() in off:return f'EDITABLE_COLLISION: {e} is the trusted script, an owner check input or the verification file'
 protected=[d for d in dict.fromkeys(s['destination'] for s in r.get('sources',[])) if d not in ed]
 for e in ed:
  for d in protected:
   el,dl=e.lower(),d.lower()
   if el==dl or dl.startswith(el+'/') or el.startswith(dl+'/'):return f'EDITABLE_OVERLAPS_SOURCE: {e} overlaps pinned source {d}'
 if r.get('domain')=='character_plate':return plate_problem(r,base)
 return None
def plate_root():
 v=CFG.get('plate_root');return Path(v) if v else None
def plate_pin(r,base):
 """The recipe's pinned contract.json source (relay_relative), or None."""
 s=next((x for x in r.get('sources',[]) if isinstance(x,dict) and x.get('destination')=='contract.json'),None)
 return s if s and 'relay_relative' in s else None
def plate_state_path(c,s):
 return plate_root()/'state'/(c['job_id']+'-'+s['sha256'].lower()[:16]+'.json')
def plate_state(c,s):
 p=plate_state_path(c,s)
 return read(p).get('attempts',{}) if p.is_file() else {}
def plate_problem(r,base):
 """Refusals specific to character_plate recipes (CODE: text), or None. Reads the pinned contract only."""
 s=plate_pin(r,base)
 if s is None:return 'PLATE_CONTRACT_MISSING: a character_plate recipe pins contract.json from the relay folder'
 p=base/s['relay_relative']
 if not p.is_file() or sha(p)!=str(s.get('sha256','')).lower():return 'PLATE_CONTRACT_HASH_MISMATCH: contract.json'
 c=read(p)
 if not isinstance(c,dict) or not isinstance(c.get('job_id'),str) or not JOBID.fullmatch(c['job_id']) or type(c.get('max_attempts_per_pose')) is not int or c['max_attempts_per_pose']<1:return 'CONTRACT_INVALID: contract needs a plain job_id and max_attempts_per_pose of at least 1'
 if plate_root() is None:return 'PLATE_ROOT_MISSING: machine.json needs plate_root for character_plate recipes'
 plates=c.get('plates') if isinstance(c.get('plates'),list) else []
 poses=[x for pl in plates if isinstance(pl,dict) for x in (pl.get('poses') or []) if isinstance(x,str)]
 att=plate_state(c,s)
 if any(att.get(x,0)>=c['max_attempts_per_pose'] for x in poses):return 'PLATE_ATTEMPTS_EXHAUSTED: %d failed runs used the limit of %d attempts per pose. To reset, delete this state file (a changed contract also starts a new counter): %s' % (c['max_attempts_per_pose'], c['max_attempts_per_pose'], plate_state_path(c,s))
 return None
def record_attempts(recipe,root,work,res,base=BASE):
 """Worker only: count one failed run against every pose of the pinned contract. Counts only when the checks ran,
 the run was not verified, and the candidate folder held at least one contract plate file. Returns True if counted."""
 if not res.get('checks') or res.get('verified') is True:return False
 s=plate_pin(recipe,base);c=read(base/s['relay_relative'])
 if not any((work/'candidate'/pl['file']).is_file() for pl in c['plates']):return False
 p=plate_state_path(c,s);p.parent.mkdir(parents=True,exist_ok=True)
 att=plate_state(c,s)
 for pl in c['plates']:
  for x in pl['poses']:att[x]=att.get(x,0)+1
 write(p,{'attempts':att})
 return True
def receipt_status(recipe,verified):
 if not verified:return 'INCOMPLETE'
 return 'ACCEPTED_PENDING_OWNER_REVIEW' if recipe.get('owner_review') else 'VERIFIED'
PLATE_READERS=('files','canvas','background','pose_count')
class PlateChanged(Exception):
 def __init__(self,name):super().__init__(name);self.name=name
def checked_hashes(root,c):
 """sha256 per contract plate, from the CHECKED lines in each plate-reading check's full output file.
 Every reader must report exactly one line per plate, and all readers must agree; otherwise PlateChanged."""
 seen={}
 for cid in PLATE_READERS:
  f=root/('check-'+cid+'.out')
  if not f.is_file():continue
  for ln in f.read_text(encoding='utf-8',errors='replace').splitlines():
   p=ln.split(' ')
   if len(p)==3 and p[0]=='CHECKED' and re.fullmatch(r'[0-9a-f]{64}',p[2]):seen.setdefault(p[1],{}).setdefault(cid,[]).append(p[2])
 out={}
 for pl in c['plates']:
  per=seen.get(pl['file'],{})
  vals={x for v in per.values() for x in v}
  if sorted(per)!=sorted(PLATE_READERS) or any(len(v)!=1 for v in per.values()) or len(vals)!=1:raise PlateChanged(pl['file'])
  out[pl['file']]=vals.pop()
 return out
def promote_plates(recipe,root,work,res):
 """Copy only the contract's plate files from work/candidate to review-pending, after binding them to the checked bytes.
 Never writes approved/. Any failure after the folder is created removes that folder."""
 c=read(work/'contract.json');s=plate_pin(recipe,BASE)
 want=checked_hashes(root,c)
 dst=plate_root()/'review-pending'/c['job_id']/root.name
 dst.mkdir(parents=True)
 try:
  files={}
  for pl in c['plates']:
   name=pl['file'];shutil.copy2(work/'candidate'/name,dst/name)
   if sha(dst/name)!=want[name]:raise PlateChanged(name)
   files[name]=want[name]
  write(dst/'plate-receipt.json',{'job_id':c['job_id'],'run_folder':root.name,'files':files,'contract_sha256':s['sha256'].lower(),'skill':{'file':recipe['skill']['file'],'sha256':recipe['skill']['sha256'].lower()},'reference_sha256':c['reference_sha256'],'needs_owner_review':recipe.get('owner_review',[]),'status':'ACCEPTED_PENDING_OWNER_REVIEW'})
 except BaseException:
  shutil.rmtree(dst,ignore_errors=True);raise
 res['promoted_path']=str(dst)
def do_write(work,recipe,decision):
 """Write the chat's text into an editable file under work/ only; returns the one-off command that shows the real effect."""
 fid=decision.get('file_id');txt=decision.get('text')
 if not isinstance(fid,str) or fid not in recipe.get('editable',[]) or not isinstance(txt,str) or not 0<len(txt)<=60000:raise ValueError('write not allowed')
 if not SAFE.fullmatch(fid) or rel_bad(fid,work):raise ValueError('unsafe write path')
 q=work/fid
 if q.resolve()!=q.absolute():raise ValueError('redirected write path')
 if q.exists() and not q.is_file():raise ValueError('write target is not a file')
 q.parent.mkdir(parents=True,exist_ok=True)
 tmp=q.with_name('.write-'+secrets.token_hex(12))
 try:
  with tmp.open('xb') as f:f.write(txt.replace('\r\n','\n').replace('\r','\n').encode('utf-8'))
  os.replace(tmp,q)
 finally:tmp.unlink(missing_ok=True)
 return f"sha256sum -- '{fid}' && wc -c -- '{fid}'"
def pending_extra(recipe,n):
 x={}
 if recipe.get('done_when'):x['done_when']=recipe['done_when']
 if 'editable' in recipe:x['editable']=recipe['editable']
 if recipe.get('skill'):
  k=recipe['skill'];x['skill']={'sha256':k['sha256']}
  if n==1:
   data=(BASE/k['file']).read_bytes()
   if hashlib.sha256(data).hexdigest()!=k['sha256'].lower():raise ValueError('SKILL_HASH_MISMATCH')
   x['skill']['text']=data.decode('utf-8')
 return x
def rm(q):
 if q.is_dir() and not q.is_symlink():shutil.rmtree(q)
 elif q.exists() or q.is_symlink():q.unlink()
def run_sh(cmd,cwd,timeout,outf):
 b=shutil.which('bash') or shutil.which('sh') or 'bash'
 with open(outf,'wb') as f:
  p=subprocess.Popen([b,'-lc',cmd],cwd=cwd,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,start_new_session=os.name!='nt',creationflags=NO_WINDOW)
  try:rc=p.wait(timeout=timeout);late=False
  except subprocess.TimeoutExpired:
   if os.name=='nt':subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],capture_output=True,creationflags=NO_WINDOW)
   else:
    try:os.killpg(p.pid,9)
    except OSError:pass
   p.wait();rc=None;late=True
 return rc,Path(outf).read_bytes()[-2000:].decode('utf-8','replace'),late
def decision_timeout_receipt(receipt,n,limit_s):
 """A session whose chat never answered request n: INCOMPLETE with a fixed stop reason, not a gateway error."""
 return dict(receipt,status='INCOMPLETE',stop_reason='DECISION_TIMEOUT',
  error='no chat decision within %d s (decision_timeout_s); waiting for request %d'%(limit_s,n))
def deliver_code_aid(root,work,recipe):
 """Copy the Code Aid canonical the relay delivered (root/code_aid.md) to work/CODE_AID.md, read-only, for coding recipes.
 Returns its sha256 for the receipt in every case, or None when nothing was delivered."""
 src=root/'code_aid.md'
 if not src.is_file():return None
 digest=sha(src)
 if recipe.get('domain')=='coding':
  dst=work/'CODE_AID.md';shutil.copy2(src,dst);os.chmod(dst,0o444)
 return digest
def finish_work(recipe,root,work,L,run=True):
 """Owner verification of a work recipe, after the agent ended. Writes work/verification.json; anything the chat wrote there is discarded first."""
 art=work/'verification.json';forged=art.exists() or art.is_symlink();rm(art)
 ed=set(recipe.get('editable',[]));ts=recipe['trusted_script'];req=DOM[recipe['domain']]
 def altered():return [s['destination'] for s in recipe['sources'] if s['destination'] not in ed and not ((work/s['destination']).is_file() and sha(work/s['destination'])==s['sha256'])]
 changed=altered();res={'schema':'work-recipe-v1','domain':recipe['domain'],'checks':[],'trusted_script_ok':True,'ignored_chat_verification':forged}
 for c in recipe['checks'] if run else []:
  target=work/ts['destination']
  if target.parent.resolve()!=target.parent.absolute():res['trusted_script_ok']=False;break
  rm(target);shutil.copy2(BASE/ts['file'],target)
  if sha(work/ts['destination'])!=ts['sha256']:res['trusted_script_ok']=False;break
  rc,tail,late=run_sh(c['command'],work,L['bash_timeout_s'],root/('check-'+c['id']+'.out'))
  res['checks'].append({'id':c['id'],'command':c['command'],'exit_code':rc,'timed_out':late,'output_tail':tail})
 changed+=[x for x in altered() if x not in changed]
 res['failed_checks']=[c['id'] for c in res['checks'] if c['exit_code']!=0]
 res['missing_checks']=[i for i in req if i not in {c['id'] for c in res['checks']}]
 res['changed_sources']=changed
 checks_ok=res['trusted_script_ok'] and not res['failed_checks'] and not res['missing_checks']
 # The editable module also runs during owner checks. Only the worker publishes either file.
 if art.exists() or art.is_symlink() or (root/'receipt.json').exists():
  res['ignored_chat_verification']=True
 res['verified']=bool(run and not res['ignored_chat_verification'] and checks_ok and not changed)
 if res['verified'] and recipe.get('promote'):
  try:promote_plates(recipe,root,work,res)
  except PlateChanged as e:res['verified']=False;res['promote_error']='PLATE_CHANGED_AFTER_CHECKS: '+e.name
  except (OSError,ValueError) as e:res['verified']=False;res['promote_error']=type(e).__name__+': '+str(e)[:300]
 write(art,res);return res
# --- general work (kind "general-work"): an ordinary assignment done by Claude Haiku in work/, then checked and reviewed.
# Results stay in the run folder's work/. Nothing is copied back to the source or anywhere else.
WORK_CAP_S=1200          # Haiku work call: kill the process tree at this age -> INCOMPLETE WORK_TIMEOUT
REVIEW_CAP_S=600         # Haiku review call
CHECK_CAP_S=600          # python_tests check
REVIEW_DIFF_CAP=200*1024
SOURCE_MAX_BYTES=200*1024*1024
SOURCE_MAX_FILES=5000
SKIP_DIRS={'.git','node_modules','.venv','__pycache__'}
CHECK_KEYS={'file_exists':{'path'},'file_contains':{'path','text'},'python_tests':{'dir'},'unchanged':{'path'}}
CHECK_EXAMPLES={'file_exists':{'type':'file_exists','path':'out/result.txt'},
 'file_contains':{'type':'file_contains','path':'README.md','text':'done'},
 'python_tests':{'type':'python_tests','dir':'tests'},
 'unchanged':{'type':'unchanged','path':'tests/test_x.py'}}
def check_example(t):
 return json.dumps(CHECK_EXAMPLES[t],separators=(',',':'))
CLAUDE_TOOLS_WORK=['Read','Edit','Write','Glob','Grep']
CLAUDE_TOOLS_REVIEW=['Read','Glob','Grep']
def pe_canonical_path():
 return CFG.get('pe_canonical_path','C:/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/PE_DRIVE_V0_2_16_CANONICAL.md')
def code_aid_canonical_path():
 return CFG.get('code_aid_canonical_path','C:/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/CODE_AID_CANONICAL_CURRENT.md')
def gw_allow_work():
 """Work call (cwd = work/): read, edit and write only inside the cwd, plus read of exactly the two canonical files the
 pe-gate hook needs (absolute permission rules: // prefix). No bare Read, Glob or Grep: those would reach any file on the PC."""
 return ['Read(./**)','Glob(./**)','Grep(./**)','Edit(./**)','Write(./**)',
  'Read('+posix_abs(pe_canonical_path())+')','Read('+posix_abs(code_aid_canonical_path())+')']
def posix_abs(p):
 """Absolute permission-rule form Claude Code matches on Windows: //<lowercase drive>/rest (probe4: //c/... allowed, /c/... denied)."""
 m=re.match(r'^([A-Za-z]):[/\\](.*)$',p.replace('\\','/'))
 if not m:raise ValueError('GW_RULE_REFUSED: canonical path must be an absolute drive path: %r'%p)
 return '//'+m.group(1).lower()+'/'+m.group(2)
def gw_allow_review(run):
 """Review call (cwd = run folder): read-only. Absolute rules (the form that matches on Windows) for the run's work/ and pristine/,
 and the same two canonicals as the work call, so the reviewer can apply PE and Code Aid. Nothing else is readable."""
 base=posix_abs(str(Path(run)))
 out=[]
 for d in ('work','pristine'):
  out+=['Read(%s/%s/**)'%(base,d),'Glob(%s/%s/**)'%(base,d),'Grep(%s/%s/**)'%(base,d)]
 return out+['Read('+posix_abs(pe_canonical_path())+')','Read('+posix_abs(code_aid_canonical_path())+')']
def haiku_args(tools,allow,mode='dontAsk'):
 """argv for one non-interactive Haiku call (the prompt goes on stdin)."""
 return [claude_exe(),'-p','--model','haiku','--output-format','json','--no-session-persistence','--strict-mcp-config',
  '--permission-mode',mode,'--tools',*tools,'--allowedTools',*allow,'--disallowedTools',*GW_DISALLOWED]
GW_DISALLOWED=['Bash','WebFetch','WebSearch','Agent']
def claude_exe():
 return CFG.get('claude_exe') or 'C:/Users/Sophia/.local/bin/claude.exe'
def work_sources():
 return CFG.get('work_sources') or ['C:/Brainworks']
def safe_rel(p):
 """A relative path inside work/: no '..', no absolute or drive path, no backslash, no NUL, no empty part."""
 if not isinstance(p,str) or not p or any(x in p for x in ('\x00','\\',':')) or p.startswith('/'):raise ValueError('GW_PATH_REFUSED: %r'%(p,))
 parts=p.split('/')
 if any(x in ('','.','..') for x in parts):raise ValueError('GW_PATH_REFUSED: %r'%(p,))
 return '/'.join(parts)
def is_link(p):
 """True for a symlink or junction (any reparse point), or when the path cannot be read."""
 try:st=os.lstat(p)
 except OSError:return True
 return os.path.islink(p) or bool(getattr(st,'st_file_attributes',0)&0x400)
def within(child,parent):
 c=os.path.normcase(os.path.realpath(child));r=os.path.normcase(os.path.realpath(parent))
 try:return os.path.commonpath([c,r])==r
 except ValueError:return False
def normalize_checks(checks,has_source):
 """Typed checks the chat declares at start. Anything else (a free command, an unknown type, extra keys) is refused."""
 if not isinstance(checks,list) or not 1<=len(checks)<=20:raise ValueError('GW_CHECK_REFUSED: give 1 to 20 checks')
 out=[]
 for i,c in enumerate(checks):
  k='check %d: '%(i+1)
  if not isinstance(c,dict) or c.get('type') not in CHECK_KEYS:
   raise ValueError('GW_CHECK_REFUSED: %sunknown or free-form check. Allowed types: %s. Examples: %s'%(k,', '.join(sorted(CHECK_KEYS)),' '.join(check_example(x) for x in sorted(CHECK_KEYS))))
  t=c['type']
  extra=set(c)-CHECK_KEYS[t]-{'type'}
  if extra:raise ValueError('GW_CHECK_REFUSED: %s%s takes only %s, not %s. example: %s'%(k,t,sorted(CHECK_KEYS[t]),sorted(extra),check_example(t)))
  missing=sorted(CHECK_KEYS[t]-set(c))
  if missing:raise ValueError('GW_CHECK_REFUSED: %s%s needs %s. example: %s'%(k,t,', '.join("'%s'"%x for x in missing),check_example(t)))
  n={'id':'c%d'%(i+1),'type':t}
  if t=='unchanged' and not has_source:raise ValueError('GW_CHECK_REFUSED: %sunchanged needs a source'%k)
  if t=='file_contains':
   txt=c.get('text')
   if not isinstance(txt,str) or not 1<=len(txt)<=2000:raise ValueError('GW_CHECK_REFUSED: %sfile_contains text must be 1..2000 characters'%k)
   n['text']=txt
  try:
   if t=='python_tests':n['dir']=safe_rel(c.get('dir'))
   if t in ('file_exists','file_contains','unchanged'):n['path']=safe_rel(c.get('path'))
  except ValueError as e:raise ValueError('%s (check %d)'%(e,i+1))
  out.append(n)
 return out
def copy_source(src,dst,roots,max_bytes=None,max_files=None):
 """Copy a source folder into dst. Refused: outside the allowed roots, any link or junction, over the size or file caps.
 Skips .git, node_modules, .venv and __pycache__. Returns {relative path: sha256} for the copy."""
 max_bytes=SOURCE_MAX_BYTES if max_bytes is None else max_bytes
 max_files=SOURCE_MAX_FILES if max_files is None else max_files
 src=Path(src)
 if not any(within(src,r) for r in roots):raise ValueError('GW_SOURCE_REFUSED: source is not under an allowed work_sources root')
 if not src.is_dir() or is_link(src):raise ValueError('GW_SOURCE_REFUSED: source must be a real folder, not a link')
 files=[];total=0;man={}
 Path(dst).mkdir(parents=True,exist_ok=True)
 for dp,dns,fns in os.walk(src):
  for d in list(dns):
   if is_link(os.path.join(dp,d)):raise ValueError('GW_SOURCE_REFUSED: link or junction inside source: %s'%d)
  dns[:]=[d for d in dns if d not in SKIP_DIRS]
  for f in fns:
   full=os.path.join(dp,f)
   if is_link(full):raise ValueError('GW_SOURCE_REFUSED: link or junction inside source: %s'%f)
   total+=os.path.getsize(full);files.append(full)
   if len(files)>max_files:raise ValueError('GW_SOURCE_REFUSED: more than %d files'%max_files)
   if total>max_bytes:raise ValueError('GW_SOURCE_REFUSED: more than %d bytes'%max_bytes)
 import shutil
 for full in sorted(files):
  rel=os.path.relpath(full,src).replace('\\','/')
  d=Path(dst)/rel;d.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(full,d)
  man[rel]=sha(d)
 return man
def manifest_of(folder):
 """{relative path: sha256} for every regular file under folder."""
 out={};folder=Path(folder)
 if not folder.is_dir():return out
 for dp,_,fns in os.walk(folder):
  for f in fns:
   full=os.path.join(dp,f);out[os.path.relpath(full,folder).replace('\\','/')]=sha(Path(full))
 return dict(sorted(out.items()))
def general_status(checks_pass,verdict,error=None,cancelled=False):
 """Receipt status: CANCELLED or FAILED first; VERIFIED only when every check passed AND the review said PASS."""
 if cancelled:return 'CANCELLED'
 if error:return 'FAILED'
 return 'VERIFIED' if checks_pass and verdict=='PASS' else 'INCOMPLETE'
def parse_review(text):
 """The reviewer must answer JSON {"verdict": "PASS"|"FAIL", "reasons": [...]}. Anything else gives verdict None (counts as FAIL)."""
 reasons=[]
 obj=None
 s=text.strip() if isinstance(text,str) else ''
 try:obj=json.loads(s)
 except ValueError:
  m=re.search(r'\{.*\}',s,re.S)
  if m:
   try:obj=json.loads(m.group(0))
   except ValueError:obj=None
 if not isinstance(obj,dict):return {'verdict':None,'reasons':['review output was not the required JSON object']}
 v=obj.get('verdict')
 if v not in ('PASS','FAIL'):return {'verdict':None,'reasons':['review verdict must be PASS or FAIL']}
 r=obj.get('reasons',[])
 if not isinstance(r,list):r=[str(r)]
 return {'verdict':v,'reasons':[str(x)[:500] for x in r][:20]}
def kill_tree(p):
 if os.name=='nt':subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],capture_output=True,creationflags=NO_WINDOW)
 else:
  try:os.killpg(p.pid,9)
  except OSError:pass
 try:p.wait(timeout=20)
 except subprocess.TimeoutExpired:pass
def run_tree(args,cwd,cap_s,stdin_text,cancel):
 """Run a process tree hidden. Stops at cap_s or when the cancel file appears; the whole tree is killed in either case."""
 if str(args[0]).lower().endswith(('.cmd','.bat')):args=['cmd','/c']+list(args)
 t0=time.time()
 p=subprocess.Popen(args,cwd=str(cwd),stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=NO_WINDOW,start_new_session=os.name!='nt')
 status='done';out=err=b'';data=stdin_text.encode('utf-8') if stdin_text is not None else None
 while True:
  try:
   out,err=p.communicate(input=data,timeout=1);break
  except subprocess.TimeoutExpired:
   data=None
   if cancel.exists():status='cancelled';kill_tree(p);out,err=p.communicate();break
   if time.time()-t0>cap_s:status='timeout';kill_tree(p);out,err=p.communicate();break
 return {'status':status,'rc':p.returncode,'out':out.decode('utf-8','replace'),'err':err.decode('utf-8','replace')[-2000:],'seconds':round(time.time()-t0,1)}
_SECRET=re.compile(r'(sk-[A-Za-z0-9_\-]{8,}|[A-Za-z0-9_\-]{40,})')
def redact(o):
 """Strip token-like keys and values from a saved CLI result."""
 if isinstance(o,dict):return {k:redact(v) for k,v in o.items() if not re.search(r'token|secret|key|auth|credential|password',k,re.I)}
 if isinstance(o,list):return [redact(x) for x in o]
 if isinstance(o,str):return _SECRET.sub('[redacted]',o)
 return o
def haiku_call(prompt,cwd,tools,allow,cap_s,root,cancel,name):
 """One non-interactive Claude Haiku call through the Claude Code CLI. Saves the redacted JSON result to root/name."""
 args=haiku_args(tools,allow)
 r=run_tree(args,cwd,cap_s,prompt,cancel)
 try:env=redact(json.loads(r['out']))
 except ValueError:env={'unparsed_output_tail':_SECRET.sub('[redacted]',r['out'][-4000:])}
 write(root/name,{'status':r['status'],'exit_code':r['rc'],'seconds':r['seconds'],'stderr_tail':_SECRET.sub('[redacted]',r['err'][-1000:]),'cli':env})
 r['text']=env.get('result','') if isinstance(env,dict) and isinstance(env.get('result'),str) else ''
 return r
def run_check(c,work,pristine_man,cancel):
 """Run one declared check. Returns {'id','type','passed','detail'}. Never runs free text."""
 res={'id':c['id'],'type':c['type'],'passed':False}
 try:
  if c['type']=='python_tests':
   d=work/c['dir']
   if is_link(d) or not d.is_dir():res['detail']='dir missing';return res
   r=run_tree([sys.executable,'-I','-B','-m','unittest','discover','-s',c['dir'],'-v'],work,CHECK_CAP_S,None,cancel)
   res.update(passed=r['status']=='done' and r['rc']==0,detail=(r['status'],r['rc'],(r['err'] or '')[-600:]))
   return res
  target=work/c['path']
  if c['type']!='unchanged' and is_link(target):res['detail']='link refused';return res
  if c['type']=='file_exists':res['passed']=target.is_file();return res
  if c['type']=='file_contains':
   res['passed']=target.is_file() and c['text'] in target.read_text(encoding='utf-8',errors='replace');return res
  if c['type']=='unchanged':
   cur=manifest_of(target) if target.is_dir() else ({c['path']:sha(target)} if target.is_file() else {})
   cur={(c['path']+'/'+k if target.is_dir() else k):v for k,v in cur.items()}
   want={k:v for k,v in pristine_man.items() if k==c['path'] or k.startswith(c['path']+'/')}
   res['passed']=bool(want) and cur==want;return res
 except OSError as e:res['detail']=type(e).__name__;return res
 return res
def change_list(work,pristine_man):
 cur=manifest_of(work)
 added=[{'path':k,'sha256':v} for k,v in cur.items() if k not in pristine_man]
 changed=[{'path':k,'sha256':v} for k,v in cur.items() if k in pristine_man and pristine_man[k]!=v]
 removed=[k for k in pristine_man if k not in cur]
 return added,changed,removed
def unified_diff(pristine,work,added,changed,removed,cap=REVIEW_DIFF_CAP):
 """Unified diff of work/ against the pristine copy, text files only, capped."""
 import difflib
 parts=[];size=0;rels=[a['path'] for a in added]+[c['path'] for c in changed]+list(removed)
 for rel in sorted(set(rels)):
  a=pristine/rel if (pristine/rel).is_file() else None
  b=work/rel if (work/rel).is_file() else None
  def txt(f):
   if f is None:return []
   raw=f.read_bytes()
   if b'\x00' in raw:return None
   return raw.decode('utf-8','replace').splitlines(True)
  ta,tb=txt(a),txt(b)
  if ta is None or tb is None:chunk='Binary file %s differs (not shown)\n'%rel
  else:chunk=''.join(difflib.unified_diff(ta,tb,'pristine/'+rel,'work/'+rel))
  if size+len(chunk.encode('utf-8'))>cap:parts.append('\n[diff truncated at %d bytes]\n'%cap);break
  parts.append(chunk);size+=len(chunk.encode('utf-8'))
 return ''.join(parts)
def review_prompt(task,checks,results,diff):
 return ('You are an independent reviewer. Another agent did the task below inside work/. You may read files in work/ '
  'and the pristine copy under pristine/ with Read, Glob and Grep only. You cannot edit anything.\n\n'
  'FOLLOW PE and Code Aid: read the PE canonical and the Code Aid canonical named in the notes if you need them.\n\n'
  'TASK:\n'+task+'\n\nDECLARED CHECKS (the relay ran them; results below):\n'+json.dumps(results,indent=1)+
  '\n\nUNIFIED DIFF of work/ against the pristine copy:\n'+diff+
  '\n\nAnswer with ONLY a JSON object, no prose: {"verdict": "PASS" or "FAIL", "reasons": ["..."]}. '
  'Before judging, Read each changed file under work/ with the Read tool, and put in reasons one line quoted from each changed file. '
  'PASS only if the diff does what the task asks and nothing else changed.')
def general_run(root):
 """Run one general-work session: Haiku works in work/, the relay runs the declared checks itself, a second Haiku call reviews,
 then the receipt is written. Nothing is copied out of the run folder."""
 cancel=root/'CANCEL';recipe=read(root/'recipe.json');work=root/'work';pristine=root/'pristine'
 man=read(root/'source_manifest.json') if (root/'source_manifest.json').exists() else {}
 rec={'schema':'general-work-v1','task':recipe['task'],'checks_sha256':recipe.get('checks_sha256'),'code_aid_sha256':(recipe.get('code_aid') or {}).get('canonical_sha256'),'applied':False,'source':recipe.get('source') or None}
 def finish(status,**extra):
  write(root/'receipt.json',dict(rec,status=status,**extra))
 try:
  if cancel.exists():return finish('CANCELLED',error='cancelled before start')
  PEP=pe_canonical_path();CAP=code_aid_canonical_path()
  prompt=('TASK (from the owner through the relay):\n'+recipe['task']+'\n\n'
   'DECLARED CHECKS (fixed; the relay runs these after you finish):\n'+json.dumps([{k:v for k,v in c.items() if k!='id'} for c in recipe['checks']],indent=1)+'\n\n'
   'Work only inside this folder. Do not touch anything outside it. Do not change the tests unless the task says so.\n'
   'FOLLOW PE and Code Aid: before editing, read the PE canonical '+PEP+' and the Code Aid canonical '+CAP+' in full, then follow them.\n')
  w=haiku_call(prompt,work,CLAUDE_TOOLS_WORK,gw_allow_work(),WORK_CAP_S,root,cancel,'haiku_work.json')
  if w['status']=='cancelled':return finish('CANCELLED',error='cancelled while the work call ran')
  if w['status']=='timeout':
   added,changed,removed=change_list(work,man)
   return finish('INCOMPLETE',stop_reason='WORK_TIMEOUT',error='work call exceeded %d s'%WORK_CAP_S,changed=changed,added=added,removed=removed,haiku_work_exit=w['rc'],haiku_work_seconds=w['seconds'])
  results=[run_check(c,work,man,cancel) for c in recipe['checks']]
  if cancel.exists():return finish('CANCELLED',error='cancelled after the work call')
  checks_pass=all(r['passed'] for r in results)
  added,changed,removed=change_list(work,man)
  diff=unified_diff(pristine,work,added,changed,removed)
  rprompt=review_prompt(recipe['task'],recipe['checks'],results,diff)
  rv=haiku_call(rprompt,root,CLAUDE_TOOLS_REVIEW,gw_allow_review(root),REVIEW_CAP_S,root,cancel,'haiku_review.json')
  if rv['status']=='cancelled':return finish('CANCELLED',error='cancelled while the review call ran')
  verdict_obj=parse_review(rv['text']) if rv['status']=='done' else {'verdict':None,'reasons':['review call ended with status %s'%rv['status']]}
  status=general_status(checks_pass,verdict_obj['verdict'])
  failed=[r['id'] for r in results if not r['passed']]
  finish(status,checks=results,failed_checks=failed,review=verdict_obj,changed=changed,added=added,removed=removed,
   haiku_work_exit=w['rc'],haiku_work_seconds=w['seconds'],haiku_review_exit=rv['rc'],haiku_review_seconds=rv['seconds'],
   code_aid_sha256=rec['code_aid_sha256'])
 except (OSError,ValueError,KeyError) as e:
  finish('FAILED',error=type(e).__name__+': '+str(e)[:300])
  raise
def worker(root):
 if read(root/'recipe.json').get('kind')=='general-work':return general_run(root)
 recipe=read(root/'recipe.json')
 why=recipe_problem(recipe,BASE)
 if why:raise ValueError('recipe refused: '+why)
 L=limits(recipe)
 work=root/'work';work.mkdir()
 code_aid_sha=deliver_code_aid(root,work,recipe)
 sources=recipe['sources']
 for s in sources:
  if 'relay_relative' in s:s['source']=str(BASE/s['relay_relative'])
 for s in sources:
  p=FREE/s['runtime_relative'] if 'runtime_relative' in s else Path(s['source'])
  if not p.is_file() or sha(p)!=s['sha256']:raise ValueError('approved input hash mismatch')
  q=work/s['destination'];q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
  if sha(q)!=s['sha256']:raise ValueError('copy hash mismatch')
 if recipe.get('trusted_script'):
  s=recipe['trusted_script'];p=BASE/s['file']
  if sha(p)!=s['sha256']:raise ValueError('trusted script changed')
  (work/s['destination']).parent.mkdir(parents=True,exist_ok=True)
  if recipe.get('kind')!='work':shutil.copy2(p,work/s['destination'])
 if recipe.get('domain')=='character_plate':
  inbox=plate_root()/'inbox'/read(work/'contract.json')['job_id'];inbox.mkdir(parents=True,exist_ok=True)
  write(work/'plate_paths.json',{'inbox':str(inbox)})
 cmd={c['id']:c['command'] for c in recipe['commands']}
 allowed=frozenset(cmd.values())
 allowed=set(allowed)
 secret=secrets.token_hex(24)
 bridge=root/'bridge';bridge.mkdir()
 cancel=root/'CANCEL'
 class H(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_POST(self):
   if self.path!=f'/{secret}/v1/responses':self.send_error(404);return
   if cancel.exists():self.send_error(409,'cancelled');return
   nbytes=int(self.headers.get('Content-Length',0))
   if not 0<nbytes<=2_000_000:self.send_error(413);return
   body=json.loads(self.rfile.read(nbytes))
   n=len(list(bridge.glob('request-*.json')))+1
   write(bridge/f'request-{n}.json',body)
   # Expose only task, tool results and prior model messages, not full raw provider metadata.
   visible=[]
   for it in body.get('input',[]):
    if it.get('type')=='function_call_output':
     visible.append({'type':'tool_result','call_id':it.get('call_id'),'output':str(it.get('output',''))[:24000]})
    elif it.get('type')=='function_call':
     visible.append({'type':'prior_call','call_id':it.get('call_id'),'name':it.get('name'),'arguments':it.get('arguments')})
   write(root/'pending.json',{'request_id':n,'task':recipe['task'],'available_commands':recipe['commands'],'recent_results':visible[-10:],**pending_extra(recipe,n)})
   response=bridge/f'response-{n}.json'
   end=time.monotonic()+L['decision_timeout_s']
   while not response.exists() and not cancel.exists() and time.monotonic()<end:time.sleep(.1)
   if not response.exists() and not cancel.exists():timeouts.append(n)
   if cancel.exists() or not response.exists():
    self.send_error(409 if cancel.exists() else 504,'cancelled' if cancel.exists() else 'decision timeout');return
   decision=read(response)
   if decision['kind']=='command':
    command=cmd.get(decision['command_id'])
    if command is None:self.send_error(400);return
    output=[{'type':'function_call','id':f'fc{n}','call_id':f'call{n}','name':'bash','arguments':json.dumps({'command':command,'description':decision.get('description','Approved recipe command')[:200]})}]
   elif decision['kind']=='write':
    try:command=do_write(work,recipe,decision)
    except (ValueError,OSError):self.send_error(400);return
    allowed.add(command)
    output=[{'type':'function_call','id':f'fc{n}','call_id':f'call{n}','name':'bash','arguments':json.dumps({'command':command,'description':'Show the real effect of the write'})}]
   else:
    output=[{'type':'message','id':f'msg{n}','role':'assistant','status':'completed','content':[{'type':'output_text','text':decision['text'],'annotations':[]}]}]
   data=json.dumps({'id':f'relay-{n}','status':'completed','model':'current-chat-relay','output':output,'usage':{'input_tokens':0,'output_tokens':0}}).encode()
   self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 timeouts=[]  # request numbers that got no chat decision within decision_timeout_s
 server=ThreadingHTTPServer(('127.0.0.1',0),H)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 sys.path.insert(0,str(FREE/'tests'))
 from fakes import make_session,load_runtime
 h=make_session(root,f'http://127.0.0.1:{server.server_port}/{secret}/v1',provider='openai-responses',auth='none',api_key_env=None,model='current-chat-relay',stream=False,max_turns=L['max_turns'],request_max_retries=0,stream_max_retries=0,unbounded_connection_retries=False,retry_budget_s=L['decision_timeout_s']+20,stream_idle_timeout_ms=(L['decision_timeout_s']+30)*1000,bash_timeout_s=L['bash_timeout_s'],pricing_per_token=None,shell_environment_policy={'inherit':'core','ignore_default_excludes':False})
 (h/'task.md').write_text(recipe['task'],encoding='utf-8')
 os.environ['PATH']=str(Path(sys.executable).parent)+';'+str(GIT)+';'+os.environ.get('PATH','')
 mod=load_runtime(h);a=mod.Agent(h)
 a.pre_bash_hook=lambda command:None if command.strip() in allowed and not cancel.exists() else 'Not an approved recipe command or cancelled.'
 t=time.monotonic()
 try:
  rc=a.run()
  meta={k:a.meta.get(k) for k in ('status','model_calls','bash_calls','finish_summary')}
 except Exception as e:
  rc=99;meta={'error':type(e).__name__+': '+str(e)[:300]}
 finally:
  server.shutdown();server.server_close()
 is_work=recipe.get('kind')=='work'
 if is_work:result=finish_work(recipe,root,work,L,run=not cancel.exists() and rc==0)
 if is_work and recipe.get('domain')=='character_plate':record_attempts(recipe,root,work,result)
 unchanged=all(sha(FREE/s['runtime_relative'] if 'runtime_relative' in s else Path(s['source']))==s['sha256'] for s in sources)
 artifact=work/'verification.json'
 if not is_work:result=read(artifact) if artifact.is_file() else None
 # A model final message alone cannot prove successful completion.
 verified=bool(rc==0 and unchanged and isinstance(result,dict) and result.get('verified') is True)
 receipt={'status':'CANCELLED' if cancel.exists() else receipt_status(recipe,verified),'runtime_exit':rc,'source_unchanged':unchanged,'runtime':meta,'wall_seconds':round(time.monotonic()-t,3),'verification':result,'inference_metering':'unavailable in current-chat relay','recipe':recipe['id'],'artifacts':[{ 'name':p.name,'sha256':sha(p)} for p in [artifact] if p.is_file()]}
 if recipe.get('owner_review'):receipt['needs_owner_review']=recipe['owner_review']
 if timeouts and not cancel.exists():receipt=decision_timeout_receipt(receipt,timeouts[-1],L['decision_timeout_s'])
 receipt['code_aid_sha256']=code_aid_sha
 write(root/'receipt.json',receipt)
if __name__=='__main__':
 if sys.argv[1:2]==['--detach']:  # launcher: start the worker detached, then exit at once
  launch_detached(Path(sys.argv[2]),Path(sys.argv[3]));raise SystemExit(0)
 root=Path(sys.argv[1]).resolve()
 token=secrets.token_hex(16)
 write(root/'worker.json',{'pid':os.getpid(),'token':token,'started':time.time(),'created':process_created_epoch(os.getpid())})
 stop,beat_thread=start_heartbeat(root,token)
 try:worker(root)
 except Exception as e:
  write(root/'receipt.json',{'status':'FAILED','error':type(e).__name__+': '+str(e)[:500]})
  raise
 finally:finish_heartbeat(root,token,stop,beat_thread)

