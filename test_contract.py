"""Local adversarial custody tests; actual contract logic with VM effects simulated."""
import ast
import types
import unittest
from pathlib import Path


class UserError(Exception):
    pass


class Decorator:
    def __call__(self, value): return value
    @property
    def payable(self): return self


class Model(unittest.TestCase):
    def setUp(self):
        public = types.SimpleNamespace(write=Decorator(), view=Decorator())
        message = types.SimpleNamespace(sender_address='owner', value=0)
        gl = types.SimpleNamespace(Contract=object, public=public, message=message,
            evm=types.SimpleNamespace(contract_interface=lambda c:c),
            vm=types.SimpleNamespace(UserError=UserError,run_nondet_unsafe=lambda f,v:f()))
        source = ast.parse((Path(__file__).parent/'contracts/crew_split.py').read_text())
        source.body = [n for n in source.body if not(isinstance(n,ast.ImportFrom) and n.module.startswith('genlayer'))]
        ns = {'gl':gl,'TreeMap':dict,'u256':int,'Address':str,'allow_storage':lambda c:c}
        exec(compile(source,'crew_split.py','exec'),ns)
        cls=ns['CrewSplit']
        self.c=cls.__new__(cls)
        for name,typ in cls.__annotations__.items():
            if getattr(typ,'__origin__',None) is dict: setattr(self.c,name,{})
        self.c.balance=0
        self.c.__init__(100,8)
        self.gl=gl;self.ns=ns
        test=self
        class Transfer:
            def __init__(self,recipient): self.recipient=recipient
            def emit_transfer(self,value):
                if value>test.c.balance: raise UserError('insufficient simulated custody')
                test.c.balance-=value
        ns['_EOA']=Transfer
        ns['_judge_delivery']=lambda label,memo,url:{'ok':True,'values':{'failed':url.endswith('failed'),
            'confidence':90,'quote':'The job was completed or failed.','ground':'fixture', 'page_hash':'fixturehash'}}

    def call(self,name,args=(),who='owner',value=0):
        self.gl.message.sender_address=who;self.gl.message.value=value
        self.c.balance+=value
        try: return getattr(self.c,name)(*args)
        except Exception:
            self.c.balance-=value
            raise

    def split(self,mode='shares',outcome='failed'):
        sid=self.call('create_split',('Build the jetty',mode,100,'https://example.org/'+outcome))['split_id']
        self.call('add_member',(sid,'alice','Alice',6000))
        self.call('add_member',(sid,'bob','Bobby',4000))
        self.call('lock_split',(sid,))
        return sid

    def test_no_admin_access_to_unclaimed_or_reserved_principal(self):
        sid=self.split()
        self.call('deposit',(sid,'payment memo'),who='client',value=101)
        with self.assertRaises(UserError): self.call('reclaim')
        a=self.call('claim_share',(sid,),who='alice')
        b=self.call('claim_share',(sid,),who='bob')
        self.assertEqual((a['amount'],b['amount']),(60,41))
        with self.assertRaises(UserError): self.call('reclaim')
        self.call('confirm_payout',(a['payout_id'],),who='alice')
        self.call('confirm_payout',(b['payout_id'],),who='bob')
        with self.assertRaises(UserError): self.call('confirm_payout',(a['payout_id'],),who='alice')
        self.assertEqual(self.c.balance,0)
        self.assertTrue(self.c.get_accounting()['balanced'])

    def test_refunds_belong_to_actual_depositors_once(self):
        sid=self.split('refund')
        self.call('deposit',(sid,'contribution memo'),who='client',value=201)
        self.call('deposit',(sid,'contribution memo'),who='other',value=100)
        self.call('request_freeze',(sid,'https://example.org/failed','job failed'),who='client')
        with self.assertRaises(UserError): self.call('approve_freeze',(sid,),who='client')
        self.call('approve_freeze',(sid,),who='alice')
        with self.assertRaises(UserError): self.call('finalize_freeze',(sid,),who='bob')
        self.call('approve_freeze',(sid,),who='bob')
        self.call('finalize_freeze',(sid,),who='alice')
        with self.assertRaises(UserError): self.call('claim_refund',(sid,),who='alice')
        for who,amount in [('client',201),('other',100)]:
            p=self.call('claim_refund',(sid,),who=who)
            self.assertEqual(p['amount'],amount)
            with self.assertRaises(UserError): self.call('claim_refund',(sid,),who=who)
            self.call('confirm_payout',(p['payout_id'],),who=who)
        self.assertEqual(self.c.get_split(sid)['refunded'],301)
        self.assertTrue(self.c.get_accounting()['balanced'])

    def test_delivery_cannot_be_replayed_as_refund(self):
        sid=self.split('refund','delivered')
        self.call('deposit',(sid,'payment memo'),who='client',value=101)
        self.call('release_delivery',(sid,),who='alice')
        for name in ['release_delivery','approve_freeze','finalize_freeze','claim_refund']:
            with self.assertRaises(UserError): self.call(name,(sid,),who='bob')
        with self.assertRaises(UserError): self.call('request_freeze',(sid,'https://example.org/delivered','job failed'),who='client')
        for who in ['alice','bob']:
            p=self.call('claim_share',(sid,),who=who)
            self.call('confirm_payout',(p['payout_id'],),who=who)
        self.assertEqual(self.c.balance,0)

    def test_only_renounced_value_is_reclaimable(self):
        sid=self.split();other=self.split('refund')
        self.call('deposit',(sid,'payment memo'),who='client',value=100)
        self.call('deposit',(other,'payment memo'),who='client',value=999)
        p=self.call('claim_share',(sid,),who='alice')
        self.call('disown_payout',(p['payout_id'],),who='alice')
        with self.assertRaises(UserError): self.call('reclaim',who='other')
        self.assertEqual(self.call('reclaim')['amount'],60)
        with self.assertRaises(UserError): self.call('reclaim')
        self.assertEqual(self.c.balance,1039)
        self.assertTrue(self.c.get_accounting()['balanced'])

    def test_evidence_and_ownership_are_bound(self):
        sid=self.split('refund')
        self.call('deposit',(sid,'payment memo'),who='client',value=100)
        with self.assertRaises(UserError): self.call('request_freeze',(sid,'https://example.org/other','job failed'),who='client')
        with self.assertRaises(UserError): self.call('request_freeze',(sid,'https://example.org/failed','job failed'),who='outsider')
        with self.assertRaises(UserError): self.call('release_delivery',(sid,),who='outsider')
        with self.assertRaises(UserError): self.call('release_delivery',(sid,),who='alice')
        self.assertEqual(self.c.get_split(sid)['audit_id'],'')

    def test_small_middle_share_never_spends_another_split(self):
        sid=self.call('create_split',('Build the jetty','shares',100,'https://example.org/failed'))['split_id']
        for who,bps in [('alice',4999),('tiny',1),('bob',5000)]:
            self.call('add_member',(sid,who,'Crew member',bps))
        self.call('lock_split',(sid,))
        other=self.split('refund')
        self.call('deposit',(other,'separate protected principal'),who='client',value=999)
        self.call('deposit',(sid,'first payment'),who='client',value=200)
        for who in ['alice','bob']:
            p=self.call('claim_share',(sid,),who=who)
            self.call('confirm_payout',(p['payout_id'],),who=who)
        self.call('deposit',(sid,'second payment'),who='client',value=101)
        for who in ['alice','bob']:
            p=self.call('claim_share',(sid,),who=who)
            self.call('confirm_payout',(p['payout_id'],),who=who)
        with self.assertRaises(UserError): self.call('claim_share',(sid,),who='tiny')
        self.assertEqual(self.c.get_split(sid)['paid'],301)
        self.assertEqual(self.c.balance,999)
        self.assertTrue(self.c.get_accounting()['balanced'])
        with self.assertRaises(UserError): self.c._reserve(sid,'tiny',1,'share invalid')

    def test_validator_rejects_fabricated_quote_category_and_document(self):
        body='The fuel jetty rebuild was never delivered. The deck is missing.'
        url='https://example.org/failed'
        class Return:
            def __init__(self,data): self.calldata=data
        self.gl.vm.Return=Return
        self.gl.nondet=types.SimpleNamespace(web=types.SimpleNamespace(get=lambda u:types.SimpleNamespace(body=body.encode())))
        values={'failed':True,'confidence':90,'quote':'The fuel jetty rebuild was never delivered.',
                'ground':'grounded', 'page_hash':self.ns['_digest'](url,body)}
        self.ns['_judge_delivery']=lambda label,memo,url:{'ok':True,'values':dict(values)}
        judge=self.ns['_judge_validator']
        def result(**changes): return Return({'ok':True,'values':dict(values,**changes)})
        self.assertTrue(judge(result(),'Fuel jetty rebuild','',url))
        self.assertFalse(judge(result(quote='A fabricated quote is not present.'),'Fuel jetty rebuild','',url))
        self.assertFalse(judge(result(failed=False),'Fuel jetty rebuild','',url))
        self.assertFalse(judge(result(page_hash='fabricated document'),'Fuel jetty rebuild','',url))
        self.assertFalse(judge(result(confidence=20),'Fuel jetty rebuild','',url))


if __name__=='__main__': unittest.main()
