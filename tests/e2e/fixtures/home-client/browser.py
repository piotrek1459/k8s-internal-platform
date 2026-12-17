"""Ordinary LAN-origin browser acceptance inside an isolated disposable client."""
import json
from pathlib import Path
import socket
import sys
import time
from playwright.sync_api import sync_playwright, expect

config=json.loads(Path('/fixture/client.json').read_text())
url=config['url'].rstrip('/')

def check(value,message):
    if not value: raise AssertionError(message)

with sync_playwright() as pw:
    browser=pw.chromium.launch(args=['--no-proxy-server'])
    context=browser.new_context()
    visitor=pw.request.new_context()
    page=context.new_page();page.set_default_timeout(30000)
    page.on('dialog',lambda dialog:dialog.accept())
    def api(method,path,body=None):
        return page.evaluate('''async ([method,path,body])=>{
         const r=await fetch('/api/v1'+path,{method,headers:{'Content-Type':'application/json','X-Requested-With':'fetch','Idempotency-Key':Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')},...(body===null?{}:{body:JSON.stringify(body)})});
         const text=await r.text();return [r.status,text?JSON.parse(text):null];
        }''',[method,path,body])
    def get(path):
        code,body=api('GET',path);check(code==200,'GET '+path+' failed '+str(code));return body
    def terminal(accepted,navigates=True):
        check(accepted.status==202,'Mutation failed: '+str(accepted.status))
        data=accepted.json()
        if navigates:page.wait_for_url('**/operation?op='+data['operationId'])
        state=page.get_by_text('State:',exact=True).locator('..')
        expect(state.get_by_text('succeeded',exact=True)).to_be_visible(timeout=180000)
        return data
    def click(button,method,path,navigates=True):
        with page.expect_response(lambda r:r.url.endswith('/api/v1'+path) and r.request.method==method) as r:button.click()
        return terminal(r.value,navigates)
    def details(app):page.goto(url+'/apps/'+app)
    def response_version(address,version):
        other=context.new_page()
        try:
            deadline=time.monotonic()+60
            while True:
                r=other.goto(address+'version')
                if r.status==200 and json.loads(other.locator('body').inner_text()).get('version')==version:break
                if time.monotonic()>deadline:raise AssertionError('App HTTP version did not converge')
                time.sleep(1)
        finally:other.close()
    try:
        if config['profile']=='home-https':
            check(socket.gethostbyname(config['host'])==config['address'],'Normal mDNS management lookup failed')
            page.goto('http://'+config['address']+':8080/connect')
            expect(page.get_by_text('Connect this device',exact=True)).to_be_visible()
            check(len(page.locator('input').all())==0,'Enrollment page accepts credentials')
            page.get_by_role('button',name='Test secure connection',exact=True).click()
            expect(page.get_by_text('Secure connection verified from this browser.',exact=True)).to_be_visible(timeout=30000)
            page.get_by_role('link',name='Continue to platform',exact=True).click()
        page.goto(url+'/')
        page.wait_for_url('**/setup')
        page.get_by_label('Setup code',exact=True).fill('invalid-setup-code')
        page.get_by_label('Administrator password',exact=True).fill(config['password'])
        page.get_by_label('Confirm password',exact=True).fill(config['password'])
        with page.expect_response(lambda r:r.url.endswith('/api/v1/setup') and r.request.method=='POST') as setup_response:
            page.get_by_role('button',name='Create account',exact=True).click()
        check(setup_response.value.status==401,'Invalid setup code was accepted')
        page.get_by_label('Setup code',exact=True).fill(config['setupCode'])
        with page.expect_response(lambda r:r.url.endswith('/api/v1/setup') and r.request.method=='POST') as setup_response:
            page.get_by_role('button',name='Create account',exact=True).click()
        check(setup_response.value.status==201,'Installer setup code did not create the administrator')
        page.wait_for_url('**/login')
        replay=page.evaluate('''async ([token,password])=>{const r=await fetch('/api/v1/setup',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'fetch','Authorization':'Bearer '+token},body:JSON.stringify({password})});return r.status}''',[config['setupCode'],config['password']])
        check(replay==401,'Consumed setup code did not return the required authentication refusal')
        page.get_by_label('Password',exact=True).fill(config['password'])
        page.get_by_role('button',name='Sign in',exact=True).click();page.wait_for_url('**/apps')
        secure=page.evaluate('window.isSecureContext')
        check(secure==(config['profile']=='home-https'),'HTTP test did not use an ordinary insecure LAN origin')
        check(page.evaluate('typeof crypto.randomUUID')==('function' if secure else 'undefined'),'Wrong secure-context expectation')
        check(get('/system')['privateNetwork']['profile']==config['profile'],'Unexpected profile')
        check(visitor.get(url+'/metrics').status==401,'Anonymous metrics access was accepted')
        check(page.evaluate("""async () => {
            const response = await fetch('/metrics');
            return response.status === 200 && response.headers.get('cache-control') === 'no-store'
                && (await response.text()).includes('# TYPE kip_active_operations gauge');
        }"""),'Administrator metrics missing on the management origin')
        page.goto(url+'/apps/new');page.get_by_label('Image reference').fill(config['image1'])
        page.get_by_role('button',name='Inspect image',exact=True).click();page.get_by_role('button',name='Next').click()
        page.get_by_label('Name',exact=True).fill(config['name']);page.get_by_label('Readiness path').fill('/readyz')
        page.get_by_role('button',name='Next').click()
        expect(page.locator('input[name="exposure"][value="lan"]')).to_be_checked()
        expect(page.get_by_label('LAN hostname',exact=True)).to_have_count(0)
        page.get_by_role('button',name='Next').click();page.get_by_role('button',name='Next').click()
        accepted=click(page.get_by_role('button',name='Deploy',exact=True),'POST','/apps',False);app=accepted['applicationId']
        Path('/fixture/app.json').write_text(json.dumps({'id':app}))
        details(app);expect(page.get_by_role('link',name='Open application',exact=True)).to_be_visible(timeout=150000)
        app_url=page.get_by_role('link',name='Open application',exact=True).get_attribute('href')
        host=app_url.split('//',1)[1].split(':',1)[0].split('/',1)[0]
        check(socket.gethostbyname(host)==config['address'],'Normal app mDNS lookup failed')
        check(not context.cookies(app_url),'Management cookies were sent to app origin')
        cookie=context.cookies(url)[0]
        check(cookie['httpOnly'] and cookie['sameSite']=='Strict' and cookie['secure']==secure,'Wrong management cookie attributes')
        if secure:check(cookie['name']=='__Host-platform_session','HTTPS cookie prefix missing')
        response_version(app_url,'v1');original=get('/apps/'+app)['lastSuccessfulRevision']
        application=context.new_page();application.goto(app_url+'version')
        check(application.evaluate("async () => (await fetch('/metrics')).status") == 404,
              'Demo origin unexpectedly routed metrics')
        original_cookie=cookie['value']
        attempted_cookie=('__Host-platform_session=forged; Domain=local; Path=/; Secure; SameSite=Strict' if secure else
                          'platform_session=forged; Domain='+config['address']+'; Path=/; SameSite=Strict')
        application.evaluate('value=>document.cookie=value',attempted_cookie)
        check(context.cookies(url)[0]['value']==original_cookie,'Application shadowed the management cookie')
        cross=application.evaluate('''async u=>{try {await fetch(u+'/api/v1/auth/session',{method:'DELETE',credentials:'include',headers:{'X-Requested-With':'fetch'}});return 'allowed'}catch{return 'blocked'}}''',url)
        check(cross=='blocked','App origin could mutate platform session');application.close()
        for destination,headers in ((url,{'Host':'unconfigured.local'}),(app_url.rstrip('/'),{'X-Forwarded-Host':config['host'],'X-Forwarded-Proto':'https'})):
            try:
                r=visitor.get(destination+'/api/v1/auth/me',headers=headers)
            except Exception as error:
                # Node derives SNI from an explicit Host header. Require the
                # server's specific unrecognized-name alert, never a generic
                # trust/DNS/timeout failure, for this unknown-host negative.
                check(secure and headers.get('Host')=='unconfigured.local' and
                      ('tlsv1 unrecognized name' in str(error) or 'SSL alert number 112' in str(error)),
                      'Unexpected transport failure in host-boundary probe')
            else:check(r.status in (404,421),'Unknown/forwarded app host reached management')
        page.goto(url+'/apps/'+app+'/update');page.get_by_label('Image reference').fill(config['image2'])
        click(page.get_by_role('button',name='Apply update',exact=True),'PATCH','/apps/'+app);response_version(app_url,'v2')
        details(app);page.get_by_role('button',name='History',exact=True).click()
        row=page.get_by_role('row').filter(has_text=config['image1'])
        click(row.get_by_role('button',name='Roll back',exact=True),'POST','/apps/'+app+'/rollback');response_version(app_url,'v1')
        details(app);click(page.get_by_role('button',name='Restart',exact=True),'POST','/apps/'+app+'/restart');response_version(app_url,'v1')
        page.goto(url+'/apps/'+app+'/update');page.get_by_label('Replicas',exact=True).fill('2')
        click(page.get_by_role('button',name='Apply update',exact=True),'PATCH','/apps/'+app)
        check(get('/apps/'+app)['access']['url']==app_url,'App URL changed across lifecycle')
        page.goto(url+'/settings/network');expect(page.get_by_role('heading',name='Network',exact=True)).to_be_visible()
        expect(page.get_by_text('Gateway policy: Confirmed by gateway.',exact=True)).to_be_visible(timeout=30000)
        # A failed refresh must not retain a stale policy acknowledgement. This
        # is browser transport interception, not a production failure switch.
        def network_outage(route):
            if route.request.method=='GET':route.abort()
            else:route.continue_()
        page.route('**/api/v1/network',network_outage)
        page.get_by_role('button',name='Reload saved policy',exact=True).click()
        expect(page.get_by_text('State: Status unavailable or stale.',exact=True)).to_be_visible()
        expect(page.get_by_text('Gateway policy: Confirmed by gateway.',exact=True)).to_have_count(0)
        page.unroute('**/api/v1/network',network_outage)
        page.get_by_role('button',name='Reload saved policy',exact=True).click()
        expect(page.get_by_text('Gateway policy: Confirmed by gateway.',exact=True)).to_be_visible(timeout=30000)
        expect(page.get_by_role('alert')).to_have_count(0)
        snapshot=get('/network')
        for observed in ('invalid-timestamp','2099-01-01T00:00:00Z'):
            payload=json.dumps({**snapshot,'status':{**snapshot['status'],'observedAt':observed}})
            def invalid_observation(route,*,payload=payload):
                route.fulfill(status=200,content_type='application/json',body=payload)
            page.route('**/api/v1/network',invalid_observation)
            with page.expect_response(lambda r:r.url.endswith('/api/v1/network') and r.request.method=='GET') as observation:
                page.get_by_role('button',name='Reload saved policy',exact=True).click()
            check(observation.value.json()['status']['observedAt']==observed,'The intended status fixture was not observed')
            expect(page.get_by_text('State: Status unavailable or stale.',exact=True)).to_be_visible()
            expect(page.get_by_text('Gateway policy: Confirmed by gateway.',exact=True)).to_have_count(0)
            page.unroute('**/api/v1/network',invalid_observation)
        page.get_by_role('button',name='Reload saved policy',exact=True).click()
        expect(page.get_by_text('Gateway policy: Confirmed by gateway.',exact=True)).to_be_visible(timeout=30000)
        # Browser save exercises actual source identity, CSRF, policy CAS and HTTP-safe request generation.
        with page.expect_response(lambda r:r.url.endswith('/api/v1/network') and r.request.method=='PUT') as response:
            page.get_by_role('button',name='Save access policies',exact=True).click()
        check(response.value.status==202,'Browser could not save network policy')
        state=get('/network');deadline=time.monotonic()+150
        while state['status'].get('appliedVersion')!=state['policy']['version']:
            check(time.monotonic()<deadline,'Gateway did not acknowledge policy');time.sleep(2);state=get('/network')
        # A stricter application policy must leave administration usable. The
        # gateway takes the connection source, ignoring visitor-supplied headers.
        original_policy=state['policy']
        code,restricted=api('PUT','/network',{**original_policy,'applicationCIDRs':[config['address']+'/32']})
        check(code==202,'Independent application source policy was refused')
        deadline=time.monotonic()+150
        while get('/network')['status'].get('appliedVersion')!=restricted['version']:
            check(time.monotonic()<deadline,'Restricted policy was not acknowledged');time.sleep(2)
        for fields in ({},{'X-Forwarded-For':config['address'],'X-Real-IP':config['address'],'Forwarded':'for='+config['address']}):
            r=visitor.get(app_url+'version',headers=fields)
            check(r.status==403,'Forged headers bypassed application source policy')
        check(get('/auth/me')['administratorId'],'Application policy excluded management')
        code,_=api('PUT','/network',{**original_policy,'version':restricted['version'],'managementCIDRs':[config['address']+'/32']})
        check(code==409,'Self-lockout policy was accepted')
        code,restored=api('PUT','/network',{**original_policy,'version':restricted['version']})
        check(code==202,'Application source policy could not be restored')
        deadline=time.monotonic()+150
        while get('/network')['status'].get('appliedVersion')!=restored['version']:
            check(time.monotonic()<deadline,'Restored policy not acknowledged');time.sleep(2)
        response_version(app_url,'v1')
        # Restrict administration to this actual client, retaining broad app
        # access. The agent's host is now excluded: its live gateway probe must
        # acknowledge the stamped policy even on the real HTTP 403 response.
        code,limited=api('PUT','/network',{**original_policy,'version':restored['version'],'managementCIDRs':[config['clientAddress']+'/32']})
        check(code==202,'Current-client management restriction was refused')
        deadline=time.monotonic()+150
        while get('/network')['status'].get('appliedVersion')!=limited['version']:
            check(time.monotonic()<deadline,'Gateway did not acknowledge management denial for the agent peer');time.sleep(2)
        check(get('/auth/me')['administratorId'],'Current administrator lost access')
        response_version(app_url,'v1')
        code,reset=api('PUT','/network',{**original_policy,'version':limited['version']})
        check(code==202,'Management policy could not be restored')
        deadline=time.monotonic()+150
        while get('/network')['status'].get('appliedVersion')!=reset['version']:
            check(time.monotonic()<deadline,'Restored management policy not acknowledged');time.sleep(2)
        details(app);expect(page.get_by_role('link',name='Open application',exact=True)).to_have_attribute('href',app_url)
        click(page.get_by_role('button',name='Delete',exact=True),'DELETE','/apps/'+app)
        check(get('/apps/'+app+'/revisions')['items'],'Deleted application lost history')
        Path('/fixture/result.json').write_text(json.dumps({'profile':config['profile'],'app':app,'url':app_url,'host':host,'secureContext':secure,'checks':['normal DNS','ordinary TLS trust' if secure else 'insecure LAN context','UI deploy','update','rollback','restart','scale','stable URL','cookie isolation','app-origin refusal','UI policy save','gateway acknowledgement','delete/history']}))
    except Exception:
        Path('/fixture/browser-failure.txt').write_text(page.url+'\n'+page.locator('body').inner_text()[:4000])
        raise
    finally:visitor.dispose();context.close();browser.close()
