"""Public-foundation recovery provenance and startup-order regressions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'installer'))
import maintenance as m

def snapshot(public=True):
    identity={'platformVersion':'0.0.1','platformCommit':'a'*40,'k3sVersion':'v1.36.5+k3s1',
              'architecture':'arm64','nodeName':'test','installationID':'123456abcdef'}
    uid=str(uuid.uuid4());path=m.STORAGE/('pvc-'+uid+'_platform-system_platform-metadata')
    plan={'identity':identity,'deployments':[{'namespace':'platform-system','name':'platform','uid':'broker','replicas':1}],
          'volumes':[{'namespace':'platform-system','name':'platform-metadata','uid':uid,'path':str(path),'pvUID':str(uuid.uuid4())}],
          'database':str(path/'platform.db'),'schemas':[],'charts':[],'capturedAt':1,'home':None,'agent':None}
    if public:
        resources={k:str(uuid.uuid4()) for k in ('deployment','configuration','service','account','role','binding','clusterRole','clusterBinding','class','tls')}
        plan['deployments'].append({'namespace':'platform-system','name':'platform-public','uid':resources['deployment'],'replicas':1})
        plan['publicGateway']={'configuration':{'schemaVersion':1,'stage':'foundation','installationID':identity['installationID'],
            'appsNamespace':'platform-apps','tlsSecretName':'platform-public-tls','image':'docker.io/library/traefik@sha256:'+'a'*64},
            'resources':resources,'certificateSHA256':'b'*64}
    return plan,identity

class PublicGatewayTests(unittest.TestCase):
    def test_existing_and_public_snapshot_shapes_are_accepted(self):
        for enabled in (False,True):
            with self.subTest(public=enabled):
                plan,identity=snapshot(enabled)
                self.assertEqual(len(m.validate_plan(plan,identity)),1)

    def test_public_deployment_requires_its_bound_snapshot_descriptor(self):
        plan,identity=snapshot();del plan['publicGateway']
        with self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)
        plan,identity=snapshot();plan['publicGateway']['resources']['deployment']=str(uuid.uuid4())
        with self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)
        plan,identity=snapshot();plan['deployments']=plan['deployments'][:1]
        with self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)

    def test_public_snapshot_rejects_foreign_identity_unsafe_reference_or_unknown_transport(self):
        for field,value in [('installationID','fedcba654321'),('schemaVersion',True),('stage','tunnel'),
                            ('appsNamespace','platform-system'),('tlsSecretName','platform-private-tls'),
                            ('tlsSecretName','../private'),('image','docker.io/library/traefik:latest')]:
            plan,identity=snapshot();plan['publicGateway']['configuration'][field]=value
            with self.subTest(field=field),self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)
        plan,identity=snapshot();plan['publicGateway']['resources']['foreignController']=str(uuid.uuid4())
        with self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)
        plan,identity=snapshot();plan['publicGateway']['certificateSHA256']='invalid'
        with self.assertRaises(m.MaintenanceError):m.validate_plan(plan,identity)

    def test_public_gateway_starts_after_workloads_broker_and_private_gateway(self):
        events=[]
        class Host(m.Host):
            def service(self,action,name):events.append(('service',action,name))
            def kube(self,*args):events.append(('kube',args));return {}
            def scale(self,d,replicas):events.append(('scale',d['name'],replicas))
        plan,_=snapshot()
        plan['home']={'profile':'home-https'}
        plan['deployments']=[{'namespace':'platform-system','name':'platform-public','replicas':1},
                             {'namespace':'platform-system','name':'platform-private','replicas':1},
                             {'namespace':'platform-system','name':'platform','replicas':1},
                             {'namespace':'platform-apps','name':'app-app-test','replicas':1}]
        with patch.object(m,'run'),patch.object(m,'unfence'):
            Host().resume(plan)
        self.assertEqual([x[1] for x in events if x[0]=='scale'],
                         ['app-app-test','platform','platform-private','platform-public'])
        self.assertEqual(events[-1],('service','start','platform-network'))

if __name__=='__main__':unittest.main()
