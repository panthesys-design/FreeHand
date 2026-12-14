"""Pure, read-only workstation selection. No connection, start, or migration."""
import json, sys


def select_route(devices, recipe, *, required_device=None, preferred_device=None,
                 expected_recipe_sha256=None, active_session=None, uncertain_start=False):
    if active_session or uncertain_start:
        return {'status':'RECONCILE_EXISTING','session':active_session,
                'reason':'An existing or uncertain start must be reconciled on its original device; no new start.'}
    eligible=[]; rejected={}
    for d in devices:
        key=d['device_id']; p=d.get('probe') or {}
        if required_device is not None and key!=required_device:
            rejected[key]='not_required_device'; continue
        if d.get('online') is not True:
            rejected[key]='offline_or_unknown'; continue
        if p.get('schema')!='freehand-preflight-v1' or p.get('backend_ready') is not True:
            rejected[key]='preflight_unverified'; continue
        if p.get('active_worker_processes')!=0:
            rejected[key]='busy_or_unknown'; continue
        if p.get('listener') not in ('none','relay'):
            rejected[key]='port_conflict_or_unknown'; continue
        matches=[r for r in p.get('recipes',[]) if r.get('id')==recipe]
        if len(matches)!=1 or matches[0].get('inputs_verified') is not True:
            rejected[key]='recipe_or_inputs_unverified'; continue
        h=matches[0].get('recipe_sha256')
        if not isinstance(h,str) or len(h)!=64 or any(c not in '0123456789abcdef' for c in h):
            rejected[key]='invalid_recipe_hash'; continue
        if expected_recipe_sha256 and h!=expected_recipe_sha256:
            rejected[key]='recipe_revision_mismatch'; continue
        eligible.append((d,h))
    if not eligible:
        return {'status':'BLOCKED','rejected':rejected}
    if len({h for d,h in eligible})>1:
        return {'status':'REVIEW_RECIPE_REVISIONS','eligible':[{'device_id':d['device_id'],'recipe_sha256':h} for d,h in eligible],'rejected':rejected}
    eligible.sort(key=lambda t:(t[0]['device_id']!=preferred_device,t[0]['probe']['listener']!='relay',t[0]['device_id']))
    d,h=eligible[0]
    return {'status':'READY_TO_START','selected_device_id':d['device_id'],'recipe_sha256':h,'alternates':[x['device_id'] for x,_ in eligible[1:]],'rejected':rejected}

if __name__=='__main__':
    print(json.dumps(select_route(**json.load(sys.stdin)),indent=2))
