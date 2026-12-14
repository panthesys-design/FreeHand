import json,os,sys,time,shutil,hashlib,threading,secrets,re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
BASE=Path(__file__).resolve().parent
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
def worker(root):
 recipe=read(root/'recipe.json')
 work=root/'work';work.mkdir()
 sources=recipe['sources']
 for s in sources:
  p=FREE/s['runtime_relative'] if 'runtime_relative' in s else Path(s['source'])
  if not p.is_file() or sha(p)!=s['sha256']:raise ValueError('approved input hash mismatch')
  q=work/s['destination'];q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
  if sha(q)!=s['sha256']:raise ValueError('copy hash mismatch')
 if recipe.get('trusted_script'):
  s=recipe['trusted_script'];p=BASE/s['file']
  if sha(p)!=s['sha256']:raise ValueError('trusted script changed')
  shutil.copy2(p,work/s['destination'])
 cmd={c['id']:c['command'] for c in recipe['commands']}
 allowed=frozenset(cmd.values())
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
   write(root/'pending.json',{'request_id':n,'task':recipe['task'],'available_commands':recipe['commands'],'recent_results':visible[-10:]})
   response=bridge/f'response-{n}.json'
   end=time.monotonic()+300
   while not response.exists() and not cancel.exists() and time.monotonic()<end:time.sleep(.1)
   if cancel.exists() or not response.exists():
    self.send_error(409 if cancel.exists() else 504,'cancelled' if cancel.exists() else 'decision timeout');return
   decision=read(response)
   if decision['kind']=='command':
    command=cmd.get(decision['command_id'])
    if command is None:self.send_error(400);return
    output=[{'type':'function_call','id':f'fc{n}','call_id':f'call{n}','name':'bash','arguments':json.dumps({'command':command,'description':decision.get('description','Approved recipe command')[:200]})}]
   else:
    output=[{'type':'message','id':f'msg{n}','role':'assistant','status':'completed','content':[{'type':'output_text','text':decision['text'],'annotations':[]}]}]
   data=json.dumps({'id':f'relay-{n}','status':'completed','model':'current-chat-relay','output':output,'usage':{'input_tokens':0,'output_tokens':0}}).encode()
   self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 server=ThreadingHTTPServer(('127.0.0.1',0),H)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 sys.path.insert(0,str(FREE/'tests'))
 from fakes import make_session,load_runtime
 h=make_session(root,f'http://127.0.0.1:{server.server_port}/{secret}/v1',provider='openai-responses',auth='none',api_key_env=None,model='current-chat-relay',stream=False,max_turns=10,request_max_retries=0,stream_max_retries=0,unbounded_connection_retries=False,retry_budget_s=320,bash_timeout_s=35,pricing_per_token=None,shell_environment_policy={'inherit':'core','ignore_default_excludes':False})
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
 unchanged=all(sha(FREE/s['runtime_relative'] if 'runtime_relative' in s else Path(s['source']))==s['sha256'] for s in sources)
 artifact=work/'verification.json'
 result=read(artifact) if artifact.is_file() else None
 # A model final message alone cannot prove successful completion.
 verified=bool(rc==0 and unchanged and isinstance(result,dict) and result.get('verified') is True)
 write(root/'receipt.json',{'status':'CANCELLED' if cancel.exists() else 'VERIFIED' if verified else 'INCOMPLETE','runtime_exit':rc,'source_unchanged':unchanged,'runtime':meta,'wall_seconds':round(time.monotonic()-t,3),'verification':result,'inference_metering':'unavailable in current-chat relay','recipe':recipe['id'],'artifacts':[{ 'name':p.name,'sha256':sha(p)} for p in [artifact] if p.is_file()]})
if __name__=='__main__':
 root=Path(sys.argv[1]).resolve()
 try:worker(root)
 except Exception as e:
  write(root/'receipt.json',{'status':'FAILED','error':type(e).__name__+': '+str(e)[:500]})
  raise

