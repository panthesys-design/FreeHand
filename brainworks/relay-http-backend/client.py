import asyncio,json,sys,urllib.request,urllib.error
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
base=Path(__file__).resolve().parent
URL='http://127.0.0.1:18769/mcp'
async def call():
 method=sys.argv[1]
 if method=='unauth':
  try:urllib.request.urlopen(URL,timeout=5)
  except urllib.error.HTTPError as e:print(json.dumps({'unauth_status':e.code}));assert e.code==401;return
  raise RuntimeError('unauthenticated request unexpectedly accepted')
 token=(base/'.local-test-token').read_text().strip()
 async with streamablehttp_client(URL,headers={'Authorization':'Bearer '+token}) as (r,w,_):
  async with ClientSession(r,w) as s:
   await s.initialize()
   if method=='list':
    x=await s.list_tools();print(json.dumps([{'name':t.name,'annotations':t.annotations.model_dump() if t.annotations else None} for t in x.tools]));return
   args=json.loads(Path(sys.argv[2][1:]).read_text(encoding='utf-8-sig') if sys.argv[2].startswith('@') else sys.argv[2]) if len(sys.argv)>2 else json.loads(sys.stdin.read() or "{}")
   x=await s.call_tool(method,args)
   print(json.dumps({'is_error':x.isError,'result':x.structuredContent if x.structuredContent is not None else [c.model_dump() for c in x.content]},ensure_ascii=True))
asyncio.run(call())

