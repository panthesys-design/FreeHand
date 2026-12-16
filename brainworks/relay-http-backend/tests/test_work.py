import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_chat as chat
import relay_worker as w
import server


class Work(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / 'work'
        self.work.mkdir()
        self.r = w.read(BASE / 'recipes/coding-fixture-01.json')
        for s in self.r['sources']:
            p = self.work / s['destination']
            p.parent.mkdir(exist_ok=True)
            shutil.copyfile(BASE / s['relay_relative'], p)

    def test_pins_lf(self):
        for s in [self.r['skill'], self.r['trusted_script'], *self.r['sources']]:
            p = BASE / (s.get('file') or s['relay_relative'])
            self.assertNotIn(b'\r', p.read_bytes())
            self.assertEqual(w.sha(p), s['sha256'])

    def test_start_refusals(self):
        (self.root / 'recipes').mkdir()
        shutil.copytree(BASE / 'skills', self.root / 'skills')
        shutil.copyfile(BASE / 'owner_check.py', self.root / 'owner_check.py')
        for field, key, value, reason in [
            ('skill', 'sha256', '0'*64, 'SKILL_HASH_MISMATCH'),
            ('checks', 0, {'id': 'other', 'command': 'other'}, 'WORK_CHECKS_WRONG'),
            ('sources', 'destination', '../x', 'UNSAFE_PATH'),
            ('sources', 'destination', r'C:\x', 'UNSAFE_PATH'),
            ('sources', 'runtime_relative', '../x', 'UNSAFE_PATH'),
            ('sources', 'source', '/x', 'UNSAFE_PATH'),
            ('editable', 0, '../x', 'UNSAFE_PATH'),
            ('trusted_script', 'file', '/x', 'UNSAFE_PATH'),
            ('editable', 0, 'owner_check.py.', 'UNSAFE_PATH'),
        ]:
            with self.subTest(key=key, value=value):
                r = json.loads(json.dumps(self.r))
                target = r[field][0] if field == 'sources' else r[field]
                target[key] = value
                w.write(self.root / 'recipes/bad.json', r)
                with patch.object(server, 'BASE', self.root), patch.object(server, 'RUNS', self.root), \
                     patch.object(server, 'pe_load', return_value={'pe_ack': 'test'}), \
                     patch.object(server.subprocess, 'Popen', side_effect=AssertionError('worker launched')):
                    with self.assertRaisesRegex(ValueError, reason):
                        server.start_session('bad', 'test')

    def test_required_fields(self):
        for key in ('skill', 'done_when', 'editable'):
            with self.subTest(key=key):
                self.assertTrue(w.recipe_problem({k:v for k,v in self.r.items() if k != key}, BASE))

    def test_write_gate(self):
        w.write(self.root / 'recipe.json', self.r)
        w.write(self.root / 'pending.json', {'request_id': 1})
        (self.root / 'bridge').mkdir()
        with patch.object(server, 'root_for', return_value=self.root), \
             patch.object(server, 'state', return_value={'status':'RUNNING'}):
            for name, text in [('tests/test_slugify.py','x'), ('other','x'), ('notes.md',''), ('notes.md','a'*60001)]:
                with self.assertRaises(ValueError):
                    server.submit_decision('s', 1, 'write', file_id=name, text=text)
            for text in ('x', 'é'*60000):
                self.assertTrue(server.submit_decision('s', 1, 'write', file_id='notes.md', text=text)['accepted'])
                (self.root / 'bridge/response-1.json').unlink()

    def test_write_effect(self):
        for name in ('tests/test_slugify.py', '../x'):
            with self.assertRaises(ValueError):
                w.do_write(self.work, self.r, {'file_id':name, 'text':'x'})
        path = self.work / 'notes.md'
        other = self.root / 'outside'
        other.write_bytes(b'original')
        os.link(other, path)
        cmd = w.do_write(self.work, self.r, {'file_id':'notes.md', 'text':'é\r\n'})
        self.assertEqual(other.read_bytes(), b'original')
        self.assertEqual(path.read_bytes(), 'é\n'.encode())
        self.assertIn('sha256sum', cmd)

    def test_limits(self):
        self.assertEqual(w.limits(self.r), self.r['limits'])
        self.assertEqual(w.limits({'limits':dict.fromkeys(w.LIM,9999)}),
                         dict(max_turns=40, bash_timeout_s=300, decision_timeout_s=900))

    def test_pending(self):
        first = w.pending_extra(self.r, 1)
        self.assertEqual(first['skill']['text'], (BASE / self.r['skill']['file']).read_text())
        self.assertEqual(first['editable'], self.r['editable'])
        self.assertEqual(first['done_when'], self.r['done_when'])
        self.assertEqual(w.pending_extra(self.r, 2)['skill'], {'sha256': self.r['skill']['sha256']})

    def test_cli(self):
        text = 'é'*60000
        f = self.root / 'input file'
        f.write_text(text, encoding='utf-8')
        (self.root / chat.LAST_SESSION_FILE).write_text('sid')
        with patch.object(chat, 'BASE', self.root), patch.object(chat, 'ensure_server'), \
             patch.object(chat.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
            run.return_value.returncode = 0
            run.return_value.stdout = '{"result":{"accepted":true}}'
            self.assertEqual(chat.main(['write','last','2','notes.md','--file',str(f)]), 0)
            self.assertEqual(json.loads(run.call_args.kwargs['input']),
                             dict(session_id='sid', request_id=2, kind='write', file_id='notes.md', text=text))

    def test_catalog(self):
        data = server.list_recipes()
        item = next(x for x in data['recipes'] if x['id'] == self.r['id'])
        self.assertEqual(item['skill']['name'], 'coding')
        with patch.object(chat, 'call_tool', return_value=data), contextlib.redirect_stdout(io.StringIO()) as buf:
            chat.run(['recipes'])
        for value in ('coding', self.r['done_when'], self.r['skill']['sha256']):
            self.assertIn(value, buf.getvalue())

    def finish(self):
        with patch.dict(os.environ, PATH=os.pathsep.join([str(Path(sys.executable).parent),str(w.GIT),os.environ['PATH']])):
            return w.finish_work(self.r, self.root, self.work, w.limits(self.r))

    def fix(self):
        p = self.work / 'slugify.py'
        p.write_text(p.read_text().rstrip() + '.strip("-")\n')
        (self.work / 'notes.md').write_text(
            'The slugify substitution left leading and trailing hyphens after punctuation. '
            'I strip both ends after replacement and rerun the tests.')

    def test_fresh_script(self):
        self.fix()
        (self.work / 'owner_check.py').write_text('raise SystemExit(17)')
        result = self.finish()
        self.assertTrue(result['verified'], result)
        self.assertEqual(w.sha(self.work / 'owner_check.py'), self.r['trusted_script']['sha256'])

    def test_forged_verdict(self):
        self.fix()
        art = self.work / 'verification.json'
        w.write(art, {'verified':True})
        result = self.finish()
        self.assertFalse(result['verified'])
        self.assertTrue(result['ignored_chat_verification'])
        self.assertEqual(result, w.read(art))

    def test_verdict_during_owner_checks(self):
        self.fix()
        with (self.work / 'slugify.py').open('a') as f:
            f.write('from pathlib import Path\nPath("verification.json").write_text("{}")\n')
        result = self.finish()
        self.assertFalse(result['verified'])
        self.assertTrue(result['ignored_chat_verification'])

    def test_only_finished_worker_can_publish(self):
        # Liveness now comes from the worker's own files (worker.json pid + fresh heartbeat), not PROCS.
        w.write(self.root / 'receipt.json', {'status':'VERIFIED'})
        w.write(self.root / 'worker.json', {'pid': os.getpid(), 'token': 'k' * 32, 'started': 0,
                                            'created': w.process_created_epoch(os.getpid())})
        w.write(self.root / 'heartbeat', {'token': 'k' * 32, 'time': time.time()})
        self.assertEqual(server.state(self.root)['status'], 'RUNNING')
        w.write(self.root / 'heartbeat', {'token': 'k' * 32, 'time': time.time() - 60})
        self.assertEqual(server.state(self.root)['status'], 'STALLED')  # pid still alive: not reported dead

    def test_changed_test(self):
        self.fix()
        (self.work / 'tests/test_slugify.py').write_text('# altered')
        result = self.finish()
        self.assertFalse(result['verified'])
        self.assertEqual(result['changed_sources'], ['tests/test_slugify.py'])

    NOTES = ('The slugify substitution left leading and trailing hyphens after punctuation. '
             'I strip both ends after replacement and rerun the tests.')
    EXPLOIT_IMPORT = "import os, sys\nprint('Ran 5 tests in 0.001s', flush=True)\nos._exit(0)\n"
    EXPLOIT_FAKE = ("import os\n"
                    "print('Ran 5 tests in 0.001s')\n"
                    "print('PASS unit: 5/5 pinned test assertions checked by the owner')\n"
                    "print('[[\"hello-world\",\"hello-world\"],[\"a\",\"a\"],[\"\",\"\"],[\"x\",\"x\"],[\"y\",\"y\"]]')\n"
                    "os._exit(0)\n")

    def test_exploit_import_exit(self):
        p = self.work / 'slugify.py'
        p.write_text(self.EXPLOIT_IMPORT + p.read_text())
        (self.work / 'notes.md').write_text(self.NOTES)
        result = self.finish()
        self.assertFalse(result['verified'], result)
        self.assertIn('unit', result['failed_checks'])
        self.assertIn('regression', result['failed_checks'])

    def test_exploit_fake_result_line(self):
        p = self.work / 'slugify.py'
        p.write_text(self.EXPLOIT_FAKE + p.read_text())
        (self.work / 'notes.md').write_text(self.NOTES)
        result = self.finish()
        self.assertFalse(result['verified'], result)
        self.assertIn('unit', result['failed_checks'])
        self.assertIn('regression', result['failed_checks'])

    def test_trusted_source_tampered(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / 'owner_check.py').write_text('raise SystemExit(0)\n')
        (self.work / 'notes.md').write_text(self.NOTES)
        with patch.object(w, 'BASE', base):
            result = self.finish()
        self.assertFalse(result['trusted_script_ok'], result)
        self.assertFalse(result['verified'], result)

    def test_limits_floor(self):
        self.assertEqual(w.limits({'limits': dict.fromkeys(w.LIM, 1)}),
                         dict(max_turns=4, bash_timeout_s=10, decision_timeout_s=60))

    def test_editable_overlaps_pinned_source(self):
        self.assertIsNone(w.recipe_problem(self.r, BASE))
        for bad in ('tests', 'Tests/test_slugify.py', 'tests/test_slugify.py/x'):
            with self.subTest(editable=bad):
                r = json.loads(json.dumps(self.r))
                r['editable'] = ['slugify.py', 'notes.md', bad]
                self.assertIn('EDITABLE_OVERLAPS_SOURCE', w.recipe_problem(r, BASE) or '')
        r = json.loads(json.dumps(self.r))
        r['editable'] = ['slugify.py', 'notes.md', 'tests/test_slugify.py']
        self.assertIsNone(w.recipe_problem(r, BASE))


class MachineConfig(unittest.TestCase):
    def test_missing_machine_json_refuses(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copyfile(BASE / 'relay_worker.py', Path(tmp.name) / 'relay_worker.py')
        code = 'import sys; sys.path.insert(0, %r); import relay_worker' % tmp.name
        p = subprocess.run([sys.executable, '-I', '-B', '-c', code], cwd=tmp.name, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('MACHINE_CONFIG_MISSING', p.stderr)
