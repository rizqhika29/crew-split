# CrewSplit: Evidence-Gated Revenue Sharing and Escrow

## Project overview

CrewSplit is a GenLayer intelligent contract for teams that need to share project revenue or hold contributions until delivery is independently assessed. Before funds are accepted, the creator commits the job terms, evidence URL, minimum deposit, and member shares. Once locked, the roster and evidence source cannot be changed.

## Problem and approach

Small teams often rely on one person to distribute revenue or decide whether a deliverable was completed. CrewSplit encodes both outcomes: in shares mode, each deposit is allocated to members using their fixed basis-point shares; in refund mode, each contributor's deposit remains escrowed until the committed evidence supports a delivery decision. A substantiated failure can initiate a refund vote requiring two distinct crew approvals beyond the requester.

## Why GenLayer

Delivery is evidenced by public web content rather than a value supplied solely by the contract creator. The contract fetches the committed source and asks validators to independently evaluate it against the stored job terms. The decision is accepted only when validators agree on the delivery category and document hash, and validate the quoted passage against their own fetch. The resulting audit records the source, hash, quote, verdict, and execution status.

## Funds and safeguards

- Shares total exactly 10,000 basis points before locking. Allocation is computed per deposit; integer remainders go to the final member so each deposit is fully accounted for.
- Refunds return to the original depositors, not to an address nominated later.
- Claims reserve funds before payout. Only the named recipient can confirm a payout, and paid or renounced payouts cannot be emitted again.
- The deployer can reclaim only funds a recipient explicitly renounced. Unclaimed earnings and escrowed deposits remain protected.
- Delivery evidence cannot be reused as a refund decision.

## Deployment

- Network: Studionet
- Contract: [`0x966A73c2832A3028fD44da23A4c7B34EBAd43a92`](https://explorer-studio.genlayer.com/address/0x966A73c2832A3028fD44da23A4c7B34EBAd43a92)
- Deployment transaction: `0x1ae551e23271ece533f9f0c60c817f13051e73cd36dd7505ec0eb9272d1a9349`
- Constructor: `[100, 8]`
- Source SHA-256: `296b132af7d168eb0eb553e2a0127e972832972a568e074c55a3618040d775f6`

## Testing

The local contract tests pass **7/7**. The Studionet suite exercised all **24 public methods** and recorded **149 passing checks**. One final-accounting assertion initially read stale state immediately after a payout; a later read confirmed balanced accounting: 602 received, 542 paid, 60 reclaimed, and zero pending balance. The test harness now retries the final accounting view on fresh deployments.

## Limitations

The creator chooses the evidence URL; a matching quote and content hash identify what validators evaluated, but do not prove the publisher is truthful. Studionet simulates validator behavior and does not establish production multi-node agreement. Network delays or unreadable or ambiguous pages can leave funds pending. External transfer emission is recorded once, but final execution is handled by the platform; the contract deliberately has no retry path that could pay twice.
