# Architecture

One cycle, six steps, in the order a careful analyst would work — with the two places where a
model like this usually starts lying marked.

```
CoinGecko  coins/list ──► id → Solana mint
           coins/markets (solana-ecosystem 1-4, solana-meme-coins 1-2)
           search/trending
                     │
                     ▼
              build_universe()            drop pegs, dust, dead markets, duplicate tickers
                     │                     keep 559 of 1,500 rows; every drop counted with a reason
                     ▼
              shortlist_mints()           the tail, biggest markets first (policy.shortlist_size = 120)
                     │                     market cap order on purpose: choosing by score would mean
                     │                     verifying only what already looks verified
                     ▼
   ┌──────────── onchain.verify() ────────────┐
   │ CoinGecko /onchain/.../tokens/{m}/info   │  GT score, holders, top-10, authorities, deployer
   │ CoinGecko /onchain/.../tokens/{m}        │  reserves, FDV, 24h volume
   │ Solana RPC getMultipleAccounts (batched) │  supply, authorities, token program — 2nd opinion
   │ Solana RPC getTokenLargestAccounts       │  best-effort; degrades when the public RPC throttles
   └─────────────── merge() ──────────────────┘  three-state authorities, disagreements kept as flags
                     ▼
              score_token()               six terms, weights, penalties → verdict
                     │                     unverified rows get no score at all (UNVERIFIED)
                     ▼
              store.save_run() + diff()   SQLite; what changed since the last run
                     ▼
              brief.render() + board.json + export()/server()/mcp
```

## Decisions worth defending

**Three-state authorities.** `None` (unread) / `"revoked"` / address. A boolean loses the
difference between "cannot be printed" and "we did not look", and this gate's whole promise is
that difference. `tests/test_onchain.py` pins it.

**A disagreement is data.** When GeckoTerminal and the chain disagree about an authority, the row
is read as *live* and carries the disagreement. Refusing to average the two is the point.

**The gate does not score what nobody verified.** A market-only score for an unverified token would
look like a result and isn't; those rows get `UNVERIFIED` and a separate queue. The board's claim
("25 passed") is then exact rather than approximate.

**Renormalisation over imputation.** A term with no data is dropped and the weights renormalise.
A key-less run is scored on safety + market only, which is honest about how thin the evidence is,
and the drawer shows which terms were `n/a`.

**No fair value.** See `radar/research.py` and the README; the fit statistics are printed on the
page rather than hidden in a notebook.

## Failure behaviour

- CoinGecko 429 → tier pacing + backoff, then a stale cached answer marked `source: cache`.
- Solana RPC 429 on an indexed method → `RpcUnavailable`, retried zero times, row degrades to the
  CoinGecko figure and says so.
- A page that fails mid-scan → the scan continues and the brief lists the failure in `notes`.
- `loop` catches per-cycle exceptions and keeps the schedule: one bad cycle is not a dead agent.

## Extending

- **A new market source**: add a fetcher that returns `ChainFacts`, merge it in `onchain.verify`.
- **A new term**: add a `_x_term()` returning `[0,1]` or `None`, a `w_x` in the policy, and one line
  in `score_token`'s weights dict. The page and the MCP tool pick it up from `model.weights`.
- **Another chain**: the universe is Solana by design (it is the track's requirement); the model
  itself is chain-agnostic once a mint map exists.
