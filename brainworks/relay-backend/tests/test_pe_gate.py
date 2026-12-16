import hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
sys.dont_write_bytecode=True
BASE=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(BASE))
had_runs=(BASE/'runs').exists()
import server
if not had_runs and not any((BASE/'runs').iterdir()):(BASE/'runs').rmdir()
TEXT='# PE test canonical\r\nrule one\r\n'
class Gate(unittest.TestCase):
 def setUp(self):
  self.tmp=Path(tempfile.mkdtemp())
  self.canon=self.tmp/'canon.md';self.canon.write_bytes(TEXT.encode())
  self.sha=hashlib.sha256(TEXT.encode()).hexdigest()
  self.ptr=self.tmp/'PE_CURRENT.json'
  self.point(self.sha)
  (self.tmp/'runs').mkdir()
  for p in (mock.patch.dict(os.environ,{'BRAINWORKS_PE_CURRENT':str(self.ptr)}),mock.patch.object(server,'RUNS',self.tmp/'runs'),mock.patch.object(server,'PROCS',{})):
   p.start();self.addCleanup(p.stop)
 def point(self,sha):
  self.ptr.write_text(json.dumps({'version':'9.9.9','canonical_path':str(self.canon),'canonical_sha256':sha}),encoding='utf-8')
 def start(self,**kw):
  with mock.patch.object(server.subprocess,'Popen') as popen:
   try:return popen,server.start_session('runtime-compatibility',**kw),None
   except Exception as e:return popen,None,e
 def test_pe_rules_returns_text_version_ack(self):
  r=server.pe_rules()
  self.assertEqual((r['version'],r['canonical_sha256'],r['pe_ack'],r['canonical']),('9.9.9',self.sha,self.sha,TEXT))
 def refused(self,**kw):
  popen,res,err=self.start(**kw)
  self.assertIsInstance(err,ValueError);self.assertIn('PE rules not loaded',str(err))
  popen.assert_not_called();self.assertEqual(list((self.tmp/'runs').iterdir()),[])
 def test_no_ack_refused(self):self.refused()
 def test_wrong_ack_refused(self):self.refused(pe_ack='0'*64)
 def test_right_ack_starts(self):
  popen,res,err=self.start(pe_ack=self.sha)
  self.assertIsNone(err);popen.assert_called_once();self.assertEqual(res['status'],'RUNNING')
  self.assertEqual(len(list((self.tmp/'runs').iterdir())),1)
 def test_hash_mismatch(self):
  self.point('0'*64)
  with self.assertRaisesRegex(ValueError,'PE_CURRENT_HASH_MISMATCH'):server.pe_rules()
  popen,res,err=self.start(pe_ack=self.sha)
  self.assertIsInstance(err,ValueError);self.assertIn('PE_CURRENT_HASH_MISMATCH',str(err))
  popen.assert_not_called();self.assertEqual(list((self.tmp/'runs').iterdir()),[])
 def test_pointer_missing(self):
  self.ptr.unlink()
  with self.assertRaisesRegex(ValueError,'PE_CURRENT_POINTER_MISSING'):server.pe_rules()
  popen,res,err=self.start(pe_ack=self.sha)
  self.assertIn('PE_CURRENT_POINTER_MISSING',str(err));popen.assert_not_called()
 def test_instructions_first_512(self):
  ins=server.mcp.instructions
  self.assertIn('pe_rules',ins[:512]);self.assertIn('pe_ack',ins[:512])
 def test_pe_rules_registered(self):
  import asyncio
  self.assertIn('pe_rules',[t.name for t in asyncio.run(server.mcp.list_tools())])
if __name__=='__main__':unittest.main()
