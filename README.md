# CrewSplit

Revenue sharing and delivery escrow for a crew on GenLayer.

Creators commit the job description, evidence URL, minimum deposit and member
shares before funding. Shares must total exactly 10,000 basis points at lock.
After locking, the membership and source cannot change.

- `shares`: members reserve cumulative earnings allocated once per deposit.
  Integer arithmetic floors each share and assigns the remainder to the last
  member, so one receipt of 101 at 60/40 pays 60/41. Earnings never decrease
  when later deposits arrive; fractional rounding is applied per receipt.
  Splitting one deposit into many can therefore change rounding by a few units.
- `refund`: contributions stay escrowed. `release_delivery` fetches the committed
  source and requires a grounded delivery verdict before enabling crew shares.
  A grounded failure instead opens `request_freeze`; two distinct crew members
  other than the requester must approve before `finalize_freeze` enables refunds.
  Refunds return each original depositor's actual contribution.

Verdicts use stored job terms and a contract-side fetch. Validators must agree
on the delivery category and exact document hash, and verify the leader's quote
against their own fetched page. Audits retain the URL, page hash, quote, verdict,
requester and execution state. Delivery audits cannot be reused for refunds.

Claims reserve funds. Only the named recipient can `confirm_payout`, which emits
one transfer and marks the payout paid atomically. A recipient can renounce a
pending payout with `disown_payout`; only these explicitly renounced amounts
become reclaimable by the deployer. Unclaimed crew earnings and deposits remain
protected. Paid and renounced payouts cannot be emitted again.

## Deployment

Network: Studionet, endpoint `https://studio.genlayer.com/api`.

Contract: `0x966A73c2832A3028fD44da23A4c7B34EBAd43a92`

[Explorer](https://explorer-studio.genlayer.com/address/0x966A73c2832A3028fD44da23A4c7B34EBAd43a92)

Deploy transaction: `0x1ae551e23271ece533f9f0c60c817f13051e73cd36dd7505ec0eb9272d1a9349`

Constructor: `[100, 8]`; dependency pinned in the contract header.

Source SHA-256: `296b132af7d168eb0eb553e2a0127e972832972a568e074c55a3618040d775f6`.

```sh
pip install -r requirements.txt
python -m unittest test_contract -v
python deploy.py
python test_deployed.py
```

`deploy.py` uses `GENLAYER_PRIVATE_KEY` or the existing local wallet file named in
its resolver. It saves public deployment metadata in `.deploy_key` and does not
copy the private key. Keep `.suite_accounts.json` private: it contains disposable
test-role keys. The on-chain suite records public transaction hashes in
`test-results.json`. RPC waits are bounded to 30 seconds per transaction;
transaction submission is never retried automatically. Run the suite on a fresh
deployment. After an interruption, inspect the recorded transaction before
restarting; a timeout does not prove the transaction failed.

## Limits

The creator chooses the source; a quote proves what that page says, not that the
publisher tells the truth. Production use needs a trusted source and durable job
identification. Test URLs return deliberately controlled plaintext fixtures from
httpbin.org and do not represent independent evidence. Studionet simulates the
validator set. An unreadable, ambiguous or changing document can leave escrow
pending until the committed source supports a usable verdict. This contract has
no substitute oracle or unilateral administrative withdrawal.

Transfer emission is distinct from eventual external-message finalization.
The contract records one emission and exposes no retry path that could pay twice.
Local tests simulate VM effects; the on-chain suite verifies the actual runtime.
