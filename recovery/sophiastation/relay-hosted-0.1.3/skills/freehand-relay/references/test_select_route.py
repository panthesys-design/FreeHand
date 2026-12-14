import unittest
from copy import deepcopy
from select_route import select_route
H='a'*64
R='runtime-compatibility'
def machine(id, online=True, ready=True, busy=0, listener='none', recipe=True, hash=H, verified=True):
    return {'device_id':id,'online':online,'probe':{'schema':'freehand-preflight-v1','backend_ready':ready,'active_worker_processes':busy,'listener':listener,'recipes':[{'id':R,'recipe_sha256':hash,'inputs_verified':verified}] if recipe else []}}
class RouterTests(unittest.TestCase):
    def test_no_fixed_primary(self): self.assertEqual(select_route([machine('b'),machine('c')],R)['status'],'READY_TO_START')
    def test_primary_offline(self): self.assertEqual(select_route([machine('a',online=False),machine('b')],R,preferred_device='a')['selected_device_id'],'b')
    def test_two_offline(self): self.assertEqual(select_route([machine('a',online=False),machine('b',online=False),machine('c')],R)['selected_device_id'],'c')
    def test_pinned_device_never_substituted(self): self.assertEqual(select_route([machine('a',online=False),machine('b')],R,required_device='a')['status'],'BLOCKED')
    def test_busy_preferred(self): self.assertEqual(select_route([machine('a',busy=1),machine('b')],R,preferred_device='a')['selected_device_id'],'b')
    def test_missing_asset(self): self.assertEqual(select_route([machine('a',verified=False),machine('b',recipe=False)],R)['status'],'BLOCKED')
    def test_other_listener(self): self.assertEqual(select_route([machine('a',listener='other'),machine('b')],R)['selected_device_id'],'b')
    def test_bad_revision(self): self.assertEqual(select_route([machine('a',hash='b'*64),machine('b')],R,expected_recipe_sha256=H)['selected_device_id'],'b')
    def test_ambiguous_revisions(self): self.assertEqual(select_route([machine('a',hash='b'*64),machine('b')],R)['status'],'REVIEW_RECIPE_REVISIONS')
    def test_uncertain_start(self): self.assertEqual(select_route([machine('a')],R,uncertain_start=True)['status'],'RECONCILE_EXISTING')
    def test_active_session(self): self.assertEqual(select_route([machine('b')],R,active_session={'device_id':'a','session_id':'real'})['status'],'RECONCILE_EXISTING')
    def test_connector_unknown(self): self.assertEqual(select_route([{'device_id':'a','online':True,'probe':None}],R)['status'],'BLOCKED')
    def test_warm_listener(self): self.assertEqual(select_route([machine('a'),machine('b',listener='relay')],R)['selected_device_id'],'b')
if __name__=='__main__': unittest.main(verbosity=2)
