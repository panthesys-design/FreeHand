import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_worker as rw  # noqa: E402
import server  # noqa: E402


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Pointers(unittest.TestCase):
    """PE and Code Aid pointer files are read the same way; the ack covers both canonicals."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.pe_body = b"PE rules v1\n"
        self.ca_body = b"Code Aid v1\n"
        self.pe_canon = self.d / "PE.md"
        self.ca_canon = self.d / "CODE_AID.md"
        self.pe_canon.write_bytes(self.pe_body)
        self.ca_canon.write_bytes(self.ca_body)
        self.pe_ptr = self.d / "PE_CURRENT.json"
        self.ca_ptr = self.d / "CODE_AID_CURRENT.json"
        self.write_pe()
        self.write_ca()
        env = mock.patch.dict(os.environ, {"BRAINWORKS_PE_CURRENT": str(self.pe_ptr),
                                           "BRAINWORKS_CODE_AID_CURRENT": str(self.ca_ptr)})
        env.start()
        self.addCleanup(env.stop)

    def write_pe(self):
        self.pe_ptr.write_text(json.dumps({"version": "0.2.16", "canonical_path": str(self.pe_canon),
                                           "canonical_sha256": sha(self.pe_body)}), encoding="utf-8")

    def write_ca(self, canonical_sha=None):
        self.ca_ptr.write_text(json.dumps({
            "schema": 1, "version": "0.2.1", "revision": 2, "release_id": "CA-0.2.1-r0002",
            "canonical_path": str(self.ca_canon),
            "canonical_sha256": canonical_sha or sha(self.ca_body)}), encoding="utf-8")

    def test_pe_rules_carries_code_aid(self):
        r = server.pe_load()
        self.assertEqual(r["code_aid"]["release_id"], "CA-0.2.1-r0002")
        self.assertEqual(r["code_aid"]["version"], "0.2.1")
        self.assertEqual(r["code_aid"]["canonical_sha256"], sha(self.ca_body))
        self.assertEqual(r["code_aid"]["canonical"], self.ca_body.decode("utf-8"))

    def test_ack_covers_both_pe_and_code_aid(self):
        r = server.pe_load()
        self.assertEqual(r["pe_ack"], sha((sha(self.pe_body) + ":" + sha(self.ca_body)).encode("utf-8")))
        self.assertNotEqual(r["pe_ack"], sha(self.pe_body))

    def test_changing_code_aid_changes_the_ack(self):
        before = server.pe_load()["pe_ack"]
        self.ca_body = b"Code Aid v1 edited\n"
        self.ca_canon.write_bytes(self.ca_body)
        self.write_ca()  # pointer hash follows the new bytes
        self.assertNotEqual(server.pe_load()["pe_ack"], before)

    def test_missing_pointer_is_refused(self):
        self.ca_ptr.unlink()
        with self.assertRaisesRegex(ValueError, "CODE_AID_POINTER_MISSING"):
            server.pe_load()

    def test_invalid_pointer_is_refused(self):
        self.ca_ptr.write_text('{"schema": 1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "CODE_AID_POINTER_INVALID"):
            server.pe_load()

    def test_missing_canonical_is_refused(self):
        self.ca_canon.unlink()
        with self.assertRaisesRegex(ValueError, "CODE_AID_CANONICAL_MISSING"):
            server.pe_load()

    def test_hash_mismatch_is_refused(self):
        self.write_ca(canonical_sha="0" * 64)
        with self.assertRaisesRegex(ValueError, "CODE_AID_HASH_MISMATCH"):
            server.pe_load()

    def test_start_is_refused_without_code_aid(self):
        self.ca_ptr.unlink()
        with self.assertRaisesRegex(ValueError, "PE rules cannot be loaded: CODE_AID_POINTER_MISSING"):
            server.start_session("runtime-compatibility", "0" * 64)


class CodeAidDelivery(unittest.TestCase):
    """The worker copies the Code Aid canonical into work/ for coding recipes and records its sha for every recipe."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "run"
        self.work = self.root / "work"
        self.work.mkdir(parents=True)
        self.body = b"Code Aid delivered\n"
        (self.root / "code_aid.md").write_bytes(self.body)

    def test_coding_work_gets_code_aid_md_read_only(self):
        digest = rw.deliver_code_aid(self.root, self.work, {"domain": "coding"})
        self.assertEqual(digest, sha(self.body))
        target = self.work / "CODE_AID.md"
        self.assertEqual(target.read_bytes(), self.body)
        self.assertFalse(os.access(target, os.W_OK))

    def test_other_domains_get_no_copy_but_still_record_the_sha(self):
        digest = rw.deliver_code_aid(self.root, self.work, {"domain": "animation"})
        self.assertEqual(digest, sha(self.body))
        self.assertFalse((self.work / "CODE_AID.md").exists())

    def test_no_code_aid_file_records_none(self):
        (self.root / "code_aid.md").unlink()
        self.assertIsNone(rw.deliver_code_aid(self.root, self.work, {"domain": "coding"}))
