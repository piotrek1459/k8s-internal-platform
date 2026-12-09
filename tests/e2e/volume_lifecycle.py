"""Retained SQLite/file reuse and guarded asynchronous reclamation workflows."""
import contextlib
import json
import secrets
import time

from persistence import body, claim, images, patch_nonce, read_data, seed_data


def wait_state(e, volume, expected, timeout=100):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = e.client.get('/volumes/' + volume)
        if value['state'] == expected:
            return value
        if value['state'] == 'deletion_blocked' and expected != 'deletion_blocked':
            raise AssertionError(value)
        time.sleep(1)
    raise AssertionError('Volume did not reach ' + expected + ': ' + json.dumps(value))


def deletion(e, volume, expected=202):
    code, result = e.client.request('DELETE', '/volumes/' + volume['id'],
                                    {'version': volume['version'], 'confirmation': volume['id']})
    assert code == expected, (code, result)
    return result


def reuse_body(image, volume):
    value = body(image)
    value['storage'] = {'existingVolumeId': volume['id'], 'mountPath': volume['mountPath']}
    return value


def finalizer(e, volume, add):
    pvc = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'pvc', volume['claimName'], '-o', 'json').stdout)
    assert pvc['metadata']['uid'] == volume['claimUID']
    marker = 'tests.platform.local/reclamation-hold'
    values = pvc['metadata'].get('finalizers', [])
    values = list(dict.fromkeys(values + [marker])) if add else [x for x in values if x != marker]
    patch = [{'op': 'test', 'path': '/metadata/uid', 'value': volume['claimUID']},
             {'op': 'test', 'path': '/metadata/resourceVersion', 'value': pvc['metadata']['resourceVersion']},
             {'op': 'add', 'path': '/metadata/finalizers', 'value': values}]
    e.kubectl('-n', 'platform-apps', 'patch', 'pvc', volume['claimName'], '--type=json', '-p', json.dumps(patch))


def assert_absent(e, volume):
    assert not json.loads(e.kubectl('-n', 'platform-apps', 'get', 'pvc', volume['claimName'],
                                   '--ignore-not-found=true', '-o', 'json').stdout or '{}')
    if volume['pvName']:
        assert not json.loads(e.kubectl('get', 'pv', volume['pvName'],
                                       '--ignore-not-found=true', '-o', 'json').stdout or '{}')


def api_lifecycle(e):
    refs = images(e)
    active = set()
    quota = 'volume-reuse-' + secrets.token_hex(4)
    standby = 'foreign-volume-' + secrets.token_hex(4)
    volume = None
    held = False
    nonce = None
    try:
        accepted, _ = e.client.mutate('POST', '/apps', body(refs['persistence-v1']))
        app = accepted['applicationId']; active.add(app)
        original_app = app
        original_revision = e.client.get('/apps/' + app)['lastSuccessfulRevision']
        seed_data(e, app)
        independent, _ = e.client.mutate('POST', '/apps', body(refs['persistence-v1']))
        independent_app = independent['applicationId']; active.add(independent_app)
        seed_data(e, independent_app)
        independent_storage, _ = claim(e, independent_app)
        original, _ = claim(e, app)
        volume = e.client.get('/volumes/' + original['volumeId'])
        assert volume['applicationId'] == app and volume['state'] == 'bound'
        assert 'creationNonce' not in volume and volume in e.client.get('/volumes')['items']
        deletion(e, volume, 409)
        e.client.mutate('PATCH', '/apps/' + app, {'version': e.client.get('/apps/' + app)['version'], 'replicas': 0})
        deletion(e, e.client.get('/volumes/' + volume['id']), 409)
        e.delete(app); active.remove(app)
        volume = wait_state(e, volume['id'], 'retained')
        assert volume['formerApplicationId'] == app and not volume['applicationId']
        for version, confirmation, expected in [(volume['version'] + 1, volume['id'], 412),
                                                 (volume['version'], 'wrong', 400)]:
            assert e.client.request('DELETE', '/volumes/' + volume['id'],
                                    {'version': version, 'confirmation': confirmation})[0] == expected
        wrong = reuse_body(refs['persistence-v1'], volume); wrong['storage']['mountPath'] = '/different'
        assert e.client.request('POST', '/apps', wrong, {'Idempotency-Key': secrets.token_hex(16)})[0] == 409

        # A foreign zero-replica controller has no Pods yet, but could recreate
        # a writer. Reuse must stop before applying its own Deployment.
        standby_doc = {'apiVersion': 'apps/v1', 'kind': 'Deployment',
                       'metadata': {'name': standby, 'namespace': 'platform-apps'},
                       'spec': {'replicas': 0, 'selector': {'matchLabels': {'test-volume': standby}},
                                'template': {'metadata': {'labels': {'test-volume': standby}},
                                             'spec': {'containers': [{'name': 'writer', 'image': refs['persistence-v1'],
                                                                      'volumeMounts': [{'name': 'data', 'mountPath': '/data'}]}],
                                                      'volumes': [{'name': 'data', 'persistentVolumeClaim': {'claimName': volume['claimName']}}]}}}}
        standby_file = e.artifacts / (standby + '.json'); standby_file.write_text(json.dumps(standby_doc))
        e.kubectl('apply', '-f', standby_file)
        refused, _ = e.client.mutate('POST', '/apps', reuse_body(refs['persistence-v1'], volume), terminal='needs_attention')
        refused_app = refused['applicationId']; active.add(refused_app)
        assert not e.resource('deployments', refused_app)
        e.kubectl('-n', 'platform-apps', 'delete', 'deployment', standby, '--cascade=foreground')
        e.delete(refused_app); active.remove(refused_app)
        volume = wait_state(e, volume['id'], 'retained')

        # A failed first deployment must also preserve the reused, already seeded
        # dataset. The owned quota rejects Deployment creation immediately.
        quota_doc = {'apiVersion': 'v1', 'kind': 'ResourceQuota', 'metadata': {'name': quota, 'namespace': 'platform-apps'},
                     'spec': {'hard': {'count/deployments.apps': '0'}}}
        quota_file = e.artifacts / (quota + '.json')
        quota_file.write_text(json.dumps(quota_doc))
        e.kubectl('apply', '-f', quota_file)
        failed, _ = e.client.mutate('POST', '/apps', reuse_body(refs['persistence-v1'], volume), terminal='needs_attention')
        failed_app = failed['applicationId']; active.add(failed_app)
        e.kubectl('-n', 'platform-apps', 'delete', 'resourcequota', quota)
        assert e.client.get('/apps/' + failed_app)['storage']['claimUID'] == original['claimUID']
        e.delete(failed_app); active.remove(failed_app)
        volume = wait_state(e, volume['id'], 'retained')

        from resilience import drop_accepted_response
        request = reuse_body(refs['persistence-v2'], volume); key = secrets.token_hex(16)
        accepted = drop_accepted_response(e.client, request, key)
        app = accepted['applicationId']; active.add(app)
        code, replay = e.client.request('POST', '/apps', request, {'Idempotency-Key': key})
        assert code == 202 and replay['deduplicated'] and replay['applicationId'] == app
        e.client.poll(accepted['operationId'])
        assert claim(e, app)[0]['claimUID'] == original['claimUID']
        read_data(e, app, 'persistence-v2')
        assert e.client.request('POST', '/apps', reuse_body(refs['persistence-v1'], volume),
                                {'Idempotency-Key': secrets.token_hex(16)})[0] == 409
        assert e.client.request('POST', '/apps/' + original_app + '/rollback',
                                {'version': e.client.get('/apps/' + original_app)['version'], 'revisionId': original_revision},
                                {'Idempotency-Key': secrets.token_hex(16)})[0] in (404, 409)
        e.delete(app); active.remove(app)
        volume = wait_state(e, volume['id'], 'retained')
        assert len(volume['applicationHistory']) == 4

        # An ownership conflict must retain a durable reservation without sending
        # a Kubernetes DELETE. Repair only the nonce on this owned test claim.
        pvc = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'pvc', volume['claimName'], '-o', 'json').stdout)
        nonce = pvc['metadata']['annotations']['platform.local/creation-nonce']
        patch_nonce(e, volume['claimName'], volume['claimUID'], 'foreign-reclamation-intent')
        deletion(e, volume)
        blocked = wait_state(e, volume['id'], 'deletion_blocked')
        pvc = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'pvc', volume['claimName'], '-o', 'json').stdout)
        assert not pvc['metadata'].get('deletionTimestamp')
        patch_nonce(e, volume['claimName'], volume['claimUID'], nonce); nonce = None
        finalizer(e, volume, True); held = True
        deletion(e, blocked)
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            pvc = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'pvc', volume['claimName'], '-o', 'json').stdout)
            if pvc['metadata'].get('deletionTimestamp'): break
            time.sleep(1)
        assert pvc['metadata'].get('deletionTimestamp'), 'No guarded delete was submitted'
        assert e.client.get('/volumes/' + volume['id'])['state'] == 'deleting'
        administrator = e.client.get('/auth/me')['administratorId']
        e.crash_broker()
        assert e.client.get('/auth/me')['administratorId'] == administrator
        assert e.client.get('/volumes/' + volume['id'])['state'] == 'deleting'
        assert e.client.request('POST', '/apps', reuse_body(refs['persistence-v1'], volume),
                                {'Idempotency-Key': secrets.token_hex(16)})[0] == 409
        finalizer(e, volume, False); held = False
        completed = wait_state(e, volume['id'], 'deleted')
        assert_absent(e, completed)
        assert completed['claimUID'] == original['claimUID'] and len(completed['applicationHistory']) == 4
        assert e.client.get('/apps/' + failed_app)['storage']['state'] == 'deleted'
        deletion(e, volume, 200)  # Original accepted version survives a lost response.
        read_data(e, independent_app, 'persistence-v1')
        assert claim(e, independent_app)[0]['claimUID'] == independent_storage['claimUID']
        assert e.client.get('/volumes/' + independent_storage['volumeId'])['state'] == 'bound'
        e.delete(independent_app); active.remove(independent_app)
        e.record('Retained volume API: data/hash reuse after failed first deployment, idempotent exclusive attach, nonce refusal, finalizer/SIGKILL recovery and verified PVC/PV reclamation', volume=volume['id'], claimUID=volume['claimUID'])
    finally:
        e.kubectl('-n', 'platform-apps', 'delete', 'resourcequota', quota, '--ignore-not-found=true', check=False)
        e.kubectl('-n', 'platform-apps', 'delete', 'deployment', standby, '--ignore-not-found=true', check=False)
        if volume and nonce:
            with contextlib.suppress(Exception): patch_nonce(e, volume['claimName'], volume['claimUID'], nonce)
        if volume and held:
            with contextlib.suppress(Exception): finalizer(e, volume, False)
        for app in active:
            with contextlib.suppress(Exception): e.delete(app)


def browser_lifecycle(test):
    from playwright.sync_api import expect
    e = test.e
    refs = images(e)
    accepted, _ = e.client.mutate('POST', '/apps', body(refs['persistence-v1']))
    original_app = accepted['applicationId']
    seed_data(e, original_app)
    original, _ = claim(e, original_app)
    e.delete(original_app)
    volume = wait_state(e, original['volumeId'], 'retained')
    app = None
    try:
        with test.page('retained-volume-browser') as page:
            test.browser_login(page)
            page.get_by_role('link', name='Volumes').click()
            card = page.get_by_role('region', name=volume['id'], exact=True)
            card.get_by_role('link', name='Deploy with this volume', exact=True).click()
            page.get_by_label('Image reference', exact=True).fill(refs['persistence-v2'])
            page.get_by_role('button', name='Inspect image', exact=True).click()
            page.get_by_role('button', name='Next').click()
            page.get_by_label('Name', exact=True).fill('reuse-browser-' + secrets.token_hex(4))
            for _ in range(2): page.get_by_role('button', name='Next').click()
            expect(page.get_by_label('Persistent storage', exact=True)).to_be_checked()
            expect(page.get_by_label('Storage source', exact=True)).to_have_value('existing')
            expect(page.get_by_label('Retained volume', exact=True)).to_have_value(volume['id'])
            expect(page.get_by_label('Mount path', exact=True)).to_have_value('/data')
            page.get_by_role('button', name='Next').click()
            accepted = test.click_mutation(page, page.get_by_role('button', name='Deploy', exact=True), 'POST', '/apps')
            app = accepted['applicationId']
            test.browser_success(page, accepted, navigates=False)
            read_data(e, app, 'persistence-v2')
            assert claim(e, app)[0]['claimUID'] == original['claimUID']
            page.get_by_role('link', name='Volumes').click()
            card.get_by_text('Attached application:', exact=False).wait_for()
            assert card.get_by_role('button', name='Delete data', exact=True).count() == 0
            e.delete(app); app = None
            card.get_by_role('button', name='Delete data', exact=True).click()
            confirm = page.get_by_role('region', name='Confirm volume deletion', exact=True)
            assert not confirm.get_by_role('button', name='Confirm deletion', exact=True).is_enabled()
            page.get_by_label('Type ' + volume['id'] + ' to confirm', exact=True).fill('wrong')
            assert not confirm.get_by_role('button', name='Confirm deletion', exact=True).is_enabled()
            page.get_by_label('Type ' + volume['id'] + ' to confirm', exact=True).fill(volume['id'])
            with page.expect_response(lambda r: r.url.endswith('/api/v1/volumes/' + volume['id']) and r.request.method == 'DELETE') as response:
                confirm.get_by_role('button', name='Confirm deletion', exact=True).click()
            assert response.value.status == 202
            completed = wait_state(e, volume['id'], 'deleted')
            card.get_by_text('Data reclamation verified.', exact=False).wait_for()
            assert_absent(e, completed)
            assert not card.get_by_role('link', name='Deploy with this volume', exact=True).count()
        e.record('Retained volume browser: list/details, exclusive reuse with original SQLite/files, attached deletion unavailable, typed confirmation and live verified reclamation status', volume=volume['id'])
    finally:
        if app:
            with contextlib.suppress(Exception): e.delete(app)
