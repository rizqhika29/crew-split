#!/usr/bin/env python3
"""Run every CrewSplit public method against Studionet; never resubmit a tx.

Each transaction has a 30-second confirmation budget. A timeout reports its
existing hash and stops dependent work so reruns cannot silently double-submit.
Test fixture URLs return deliberate plaintext documents, not independent proof.
"""
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from genlayer_py import create_account, create_client
from genlayer_py.chains import studionet
from genlayer_py.abi.calldata.decoder import decode
from deploy import find_private_key, fee_override, install_transport

ROOT = Path(__file__).resolve().parent
ENDPOINT = os.environ.get('GENLAYER_ENDPOINT', 'https://studio.genlayer.com/api')
TX_TIMEOUT = min(30, int(os.environ.get('TX_TIMEOUT', '30')))
JOB = 'Rebuild the fuel jetty and hand over the completed deck to the port authority.'
REJECTED_TEXT = 'The fuel jetty rebuild was never delivered. The port authority rejected the missing deck.'
DELIVERED_TEXT = 'The fuel jetty rebuild was completed. The port authority accepted the rebuilt deck and all work.'
NOISE_TEXT = 'This page lists opening times and reading references. It contains no information about construction.'
def fixture(text):
    return 'https://httpbin.org/base64/' + base64.b64encode(text.encode()).decode()
REJECTED, DELIVERED, NOISE = map(fixture, (REJECTED_TEXT, DELIVERED_TEXT, NOISE_TEXT))
ZERO = '0x' + '00' * 20


def leader(tx):
    row = (tx.get('consensus_data') or {}).get('leader_receipt') or {}
    return (row[0] if row else {}) if isinstance(row, list) else row


def decode_return(tx):
    result = leader(tx).get('result') or {}
    raw = base64.b64decode(result.get('raw') or '')
    if not raw or raw[0] != 0:
        raise AssertionError('missing successful return payload')
    return decode(raw[1:])


class Harness:
    def __init__(self, record):
        key, _ = find_private_key()
        self.owner = create_account(bytes.fromhex(key))
        self.client = create_client(chain=studionet, account=self.owner, endpoint=ENDPOINT)
        self.address = record['contract_address']
        install_transport(self.client)
        self.fees = fee_override(self.client)
        self.checks = 0
        self.transactions = []
        self.methods = set()

    def read(self, name, args=None):
        self.methods.add(name)
        return self.client.read_contract(address=self.address, function_name=name, args=args or [])

    def eq(self, got, expected, label):
        assert got == expected, f'{label}: expected {expected!r}, got {got!r}'
        self.checks += 1
        print(f'PASS {self.checks:03d} {label}', flush=True)

    def send(self, name, args=None, value=0, account=None, error=None):
        self.methods.add(name)
        start = time.monotonic()
        self.client.rpc_deadline = start + TX_TIMEOUT
        tx_hash = self.client.write_contract(address=self.address, function_name=name,
            args=args or [], value=value, account=account or self.owner, fees=self.fees)
        self.transactions.append({'method': name, 'tx_hash': tx_hash})
        deadline = start + TX_TIMEOUT
        time.sleep(min(8, max(0, deadline-time.monotonic())))
        tx = {}
        while time.monotonic() < deadline:
            tx = self.client.get_transaction(transaction_hash=tx_hash)
            status = tx.get('txExecutionResultName') or ''
            state = (tx.get('lifecycle') or {}).get('state')
            if status.startswith('FINISHED') and state in ('decided','finalized','canceled'):
                break
            time.sleep(min(3, max(0, deadline-time.monotonic())))
        if hasattr(self.client,'rpc_deadline'):
            del self.client.rpc_deadline
        status = tx.get('txExecutionResultName') or ''
        self.transactions[-1]['outcome'] = status
        if not status.startswith('FINISHED') or (tx.get('lifecycle') or {}).get('state') not in ('decided','finalized','canceled'):
            raise TimeoutError(f'{name}: existing tx {tx_hash} unconfirmed within {TX_TIMEOUT}s; no resubmission')
        if error is not None:
            self.eq(status, 'FINISHED_WITH_ERROR', name+' rejects invalid call')
            detail = str(leader(tx))
            assert error in detail, f'{name}: expected error {error!r}, got {detail[:1200]}'
            self.checks += 1
            return None
        self.eq(status, 'FINISHED_WITH_RETURN', name+' succeeds')
        return decode_return(tx)


def main():
    record = json.loads((ROOT/'.deploy_key').read_text())
    h = Harness(record)
    accounts = [create_account() for _ in range(5)]
    creator, alice, bob, depositor, other = accounts
    private_record = {a.address: a.key.hex() for a in accounts}
    (ROOT/'.suite_accounts.json').write_text(json.dumps(private_record, indent=2)+'\n')
    start = time.monotonic()
    print('contract:', h.address, flush=True)
    try:
        c = h.read('get_constants')
        h.eq((c['min_split_amount'], c['max_crew_members']), (100,8), 'constructor parameters')
        baseline = h.read('get_accounting')
        h.eq(baseline['balanced'], True, 'initial ledger balances')
        for method,args in [('get_split',['missing']),('get_member',['missing',alice.address]),
             ('get_members_of',['missing']),('get_payout',['missing']),('get_payouts_of',['missing']),('get_audit',['missing'])]:
            h.eq(h.read(method,args),{},method+' unknown ID')
        h.eq(h.read('get_counter',['unknown']),0,'unknown counter')

        def create(mode='shares', url=REJECTED):
            return h.send('create_split',[JOB,mode,100,url],account=creator)['split_id']
        def add(sid,who,bps):
            return h.send('add_member',[sid,who.address,'crew member',bps],account=creator)
        def get(sid): return h.read('get_split',[sid])
        def payout(pid): return h.read('get_payout',[pid])
        h.send('create_split',['a','shares',100,REJECTED],account=creator,error='label too short')
        h.send('create_split',[JOB,'invalid',100,REJECTED],account=creator,error='must be shares or refund')
        h.send('create_split',[JOB,'shares',99,REJECTED],account=creator,error='min_amount below')
        sid=create()
        add(sid,alice,6000)
        add(sid,bob,3000)
        h.send('lock_split',[sid],account=creator,error='exactly 10000')
        h.send('add_member',[sid,ZERO,'invalid member',1],account=creator,error='must not be zero')
        h.send('add_member',[sid,other.address,'invalid member',2000],account=creator,error='exceed 10000')
        h.send('update_member',[sid,bob.address,4000],account=other,error='only the split creator')
        h.send('remove_member',[sid,bob.address],account=creator)
        h.eq(h.read('get_member',[sid,bob.address]),{},'removed membership disappears')
        add(sid,bob,3000)
        h.send('update_member',[sid,bob.address,4000],account=creator)
        h.eq(get(sid)['total_bps'],10000,'stored basis points balance')
        h.eq(len(h.read('get_members_of',[sid])),2,'removed row not counted twice')
        h.send('lock_split',[sid],account=creator)
        h.send('update_member',[sid,bob.address,3000],account=creator,error='split is locked')
        h.send('deposit',[sid,'invoice payment for delivered jetty'],value=99,account=depositor,error='below min_split_amount')
        h.send('deposit',[sid,'invoice payment for delivered jetty'],value=101,account=depositor)
        h.send('reclaim',account=h.owner,error='nothing free to reclaim')
        h.send('claim_share',[sid],account=other,error='not a member')
        pa=h.send('claim_share',[sid],account=alice)
        pb=h.send('claim_share',[sid],account=bob)
        h.eq((pa['amount'],pb['amount']),(60,41),'101 units split exactly, including rounding remainder')
        h.send('claim_share',[sid],account=alice,error='no share is due')
        h.send('confirm_payout',[pa['payout_id']],account=bob,error='only the named member')
        h.send('confirm_payout',[pa['payout_id']],account=alice)
        h.send('confirm_payout',[pa['payout_id']],account=alice,error='already delivered')
        h.send('confirm_payout',[pb['payout_id']],account=bob)
        h.eq(payout(pb['payout_id'])['state'],'paid','recipient confirmation marks payout')
        h.send('deposit',[sid,'second invoice payment for delivered jetty'],value=100,account=depositor)
        pc=h.send('claim_share',[sid],account=alice)
        pd=h.send('claim_share',[sid],account=bob)
        h.eq((pc['amount'],pd['amount']),(60,40),'streaming cumulative shares after second deposit')
        h.send('disown_payout',[pc['payout_id']],account=bob,error='only the named member')
        h.send('disown_payout',[pc['payout_id']],account=alice)
        h.send('confirm_payout',[pc['payout_id']],account=alice,error='renounced')
        h.send('disown_payout',[pc['payout_id']],account=alice,error='not pending')
        h.send('reclaim',account=other,error='only the deployer')
        h.eq(h.send('reclaim',account=h.owner)['amount'],60,'deployer reclaims only explicitly disowned amount')
        h.send('confirm_payout',[pd['payout_id']],account=bob)
        h.eq(len(h.read('get_payouts_of',[sid])),4,'payout history retained')

        rid=create('refund')
        add(rid,alice,6000);add(rid,bob,4000)
        h.send('lock_split',[rid],account=creator)
        h.send('deposit',[rid,'contribution for fuel jetty reconstruction'],value=201,account=depositor)
        h.send('deposit',[rid,'second contribution for fuel jetty reconstruction'],value=100,account=other)
        h.send('claim_share',[rid],account=alice,error='pays by refund')
        h.send('release_delivery',[rid],account=alice,error='does not show a completed delivery')
        h.send('claim_refund',[rid],account=depositor,error='not in refund mode')
        h.send('request_freeze',[rid,DELIVERED,'The work was not delivered.'],account=depositor,error='committed source')
        h.send('request_freeze',[rid,REJECTED,'The work was not delivered.'],account=creator,error='only a crew member or depositor')
        audit=h.send('request_freeze',[rid,REJECTED,'The fuel jetty deck was not delivered.'],account=depositor)
        row=h.read('get_audit',[audit['audit_id']])
        h.eq(row['source_url'],REJECTED,'audit binds exact submitted and committed URL')
        expected_hash=hashlib.sha256((REJECTED+'\0'+REJECTED_TEXT).encode()).hexdigest()
        h.eq(row['page_hash'],expected_hash,'audit preserves hash of actual fetched document')
        h.eq(row['quote'].lower() in REJECTED_TEXT.lower(),True,'audit quote appears in fetched document')
        h.eq(get(rid)['audit_id'],audit['audit_id'],'returned audit ID is indexed on the correct split')
        h.send('request_freeze',[rid,REJECTED,'Repeat request is disallowed.'],account=depositor,error='already granted')
        h.send('approve_freeze',[rid],account=depositor,error='requester cannot approve')
        h.send('approve_freeze',[rid],account=other,error='only a crew member')
        h.send('approve_freeze',[rid],account=alice)
        h.send('approve_freeze',[rid],account=alice,error='already approved')
        h.send('finalize_freeze',[rid],account=bob,error='needs more approvals')
        h.send('approve_freeze',[rid],account=bob)
        h.send('finalize_freeze',[rid],account=other,error='not a member')
        h.send('finalize_freeze',[rid],account=alice)
        h.eq(h.read('get_audit',[audit['audit_id']])['executed'],True,'approved verdict executes once')
        h.send('finalize_freeze',[rid],account=alice,error='already in refund mode')
        h.send('deposit',[rid,'late deposit must never be accepted'],value=100,account=depositor,error='no longer accepts')
        h.send('claim_refund',[rid],account=alice,error='nothing left to refund')
        ra=h.send('claim_refund',[rid],account=depositor)
        rb=h.send('claim_refund',[rid],account=other)
        h.eq((ra['amount'],rb['amount']),(201,100),'refunds return exact original deposits, independent of shares')
        h.send('claim_refund',[rid],account=depositor,error='nothing left to refund')
        h.send('confirm_payout',[ra['payout_id']],account=depositor)
        h.send('confirm_payout',[rb['payout_id']],account=other)
        h.eq(get(rid)['refunded'],301,'refunds counted once on actual emission')
        h.eq(get(rid)['state'],'settled','fully returned escrow closes')
        # Negative AI path on an independently committed successful-delivery page.
        good=create('refund',DELIVERED)
        add(good,alice,6000);add(good,bob,4000)
        h.send('lock_split',[good],account=creator)
        h.send('deposit',[good,'deposit to verify successful delivery evidence'],value=100,account=depositor)
        h.send('request_freeze',[good,DELIVERED,'The work was not delivered.'],account=depositor,error='does not show a failed delivery')
        h.eq(get(good)['audit_id'],'','successful evidence cannot grant a freeze')
        h.send('release_delivery',[good],account=creator,error='only a crew member or depositor')
        release=h.send('release_delivery',[good],account=depositor)
        h.eq(release['mode'],'shares','verified delivery unlocks escrow into fixed shares')
        h.send('release_delivery',[good],account=depositor,error='not awaiting delivery')
        h.send('claim_refund',[good],account=depositor,error='not in refund mode')
        h.send('approve_freeze',[good],account=alice,error='no pending freeze')
        h.send('finalize_freeze',[good],account=alice,error='no pending freeze')
        for who in (alice,bob):
            pay=h.send('claim_share',[good],account=who)
            h.send('confirm_payout',[pay['payout_id']],account=who)
        h.send('reclaim',account=h.owner,error='nothing free to reclaim')
        deadline=time.monotonic()+TX_TIMEOUT
        a=h.read('get_accounting')
        while not a.get('balanced') and time.monotonic()<deadline:
            time.sleep(4)
            a=h.read('get_accounting')
        h.eq(a['balanced'],True,'final conservation of funds')
        h.eq((a['received'],a['paid'],a['reclaimed'],a['pending'],a['balance']),(602,542,60,0,0),'all received funds accounted for')
        h.eq(h.read('get_counter',['audit']),2,'two immutable verdict records')
        expected={'create_split','add_member','update_member','remove_member','lock_split','deposit','claim_share','claim_refund','request_freeze','approve_freeze','finalize_freeze','confirm_payout','disown_payout','reclaim','release_delivery','get_constants','get_split','get_member','get_members_of','get_payout','get_payouts_of','get_audit','get_counter','get_accounting'}
        h.eq(h.methods,expected,'all 24 public methods exercised')
        print(f'CREW_SPLIT_SUITE: {h.checks} checks passed; {len(h.transactions)} transactions; {int(time.monotonic()-start)}s',flush=True)
        return 0
    finally:
        # Public receipt evidence contains no private keys.
        (ROOT/'test-results.json').write_text(json.dumps({'contract_address':h.address,'checks_passed':h.checks,'transactions':h.transactions,'methods':sorted(h.methods)},indent=2)+'\n')

if __name__=='__main__':
    sys.exit(main())
