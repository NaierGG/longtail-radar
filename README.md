# LongTail Radar

**A screening agent for the Solana tokens nobody's front page shows.**

CoinGecko tracks 20,920 coins. Its front page shows about 300 of them. Everything below that
line is where a person loses money fastest — and there is no screen for it. LongTail Radar takes
the Solana tail, verifies every shortlisted mint twice (GeckoTerminal's on-chain data through the
CoinGecko API, and the Solana chain itself), and answers three questions per token: **can it be
rugged, can I get out, is it a real market** — then prints the two numbers a position actually
needs: the largest order the pool absorbs for ~2% price impact, and how many days of that token's
own trading volume sits in the pool.

It runs on its own: `loop` scans on an interval, SQLite remembers every run, and the next brief
says what changed. No wallet, no key of yours, no transaction is ever signed.

| | |
|---|---|
| Track | Long Tail — AI Agents with CoinGecko Data |
| Built | 2026-12-12 (all code written during the hackathon) |
| Runtime | Python 3.10+ standard library only. No dependencies, no build step |
| Data | CoinGecko API (coins, markets, onchain/GeckoTerminal) + Solana mainnet RPC |

---

## Quickstart

Three commands, no API key, no network — the repository ships the captured responses the board
below was built from:

```bash
python3 -m radar scan --offline          # 559 tokens → 505 tail → 120 verified, from data/cache
python3 -m radar export                  # one self-contained HTML at out/index.html
python3 -m radar serve --port 8787       # dashboard + JSON API at http://127.0.0.1:8787
```

Live mode, with your own CoinGecko key:

```bash
cp .env.example .env                     # then put your key in it
export COINGECKO_API_KEY=CG-...          # Analyst/Pro key; DEMO or public tier works too
python3 -m radar scan                    # live: markets + onchain + Solana RPC
python3 -m radar research                # re-run the valuation-anchor test (see below)
```

`scan` writes `out/board.json` (machine), `out/brief.md` (the agent's brief) and `out/index.html`
(the board as one file). Nothing else is needed to reproduce it.

**Verified**: `python3 -m radar scan --offline` with no API key and no network produces the same
board as the live run — 346 rows, every rank, verdict, score, cap/pool ratio and holder count
identical. The shipped cache holds the on-chain answers too, so the gate speaks in a key-less run
instead of going quiet.

### Run it on a schedule

```bash
python3 -m radar loop --interval 3600    # the agent's own cycle, every hour
```

### Use it from an AI agent (MCP)

```bash
claude mcp add longtail -- python3 -m radar mcp
```

Five read-only tools: `screen_long_tail`, `token_report`, `what_changed`, `read_brief`,
`gate_method`. A model can ask "what passed the gate this week and how big a position can I take"
and get figures it can cite, with the run time attached.

---

## What one run produces

Run of **2026-12-12 06:09 UTC** (the snapshot in `data/cache`, reproducible with `--offline`):

```
391 tokens screened · 346 in the long tail · 120 verified on chain
gate: PASS 38 · WATCH 8 · THIN 46 · TRAP 28 · not screened 226 · cross-check disagreements 0
```

It started from 1,334 distinct market rows across CoinGecko's `solana-ecosystem` and
`solana-meme-coins` boards and set aside 943 of them, each with a counted reason: 361 under $25k of
daily volume, 343 dollar pegs and wrapped/RWA wrappers, 230 under $150k of market cap, 5 with no
Solana mint, 4 duplicate tickers.

Top of the board (every figure below is from that run's `out/board.json`):

| # | Token | Verdict | Score | Market cap | Pool depth | Cap/pool | Holders | Top-10 | Mint auth. | 2% position |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | STONK | PASS | 95.1 | $41.38M | $2.46M | 16.8x | 117,898 | 21% | revoked | $24,640 |
| 2 | POPCAT | PASS | 92.3 | $24.51M | $4.10M | 6.0x | 137,124 | 42% | revoked | $41,032 |
| 3 | GRIFFAIN | PASS | 92.3 | $8.35M | $0.88M | 9.5x | 50,516 | 54% | revoked | $8,833 |
| 4 | ANSEM | PASS | 92.0 | $7.77M | $0.58M | 13.4x | 152,760 | 60% | revoked | $5,816 |
| 5 | TROLL | PASS | 91.1 | $19.62M | $1.04M | 18.8x | 68,780 | 30% | revoked | $10,428 |

And the other half of the job — what it caught, with the reason:

```
$BABYDOGE  the top 10 token accounts hold 100% of supply                      ($38.9M cap, $96k in pools)
$DOG       top 10 hold 98% · market cap is 1,319x the pool reserves            ($62.6M cap, $47k in pools)
$RIF       live mint authority over supply in 10 accounts, 6 holders          ($37.8M cap, no pool)
```

![The board](screenshots/1-board.png)

| a token's drawer | the trap filter |
|---|---|
| ![Drawer](screenshots/2-drawer.png) | ![Traps](screenshots/3-traps.png) |

---

## How the score works

Six terms, each in `[0, 1]`, under the weights in `config/policy.json`; times 100, minus the
penalty each flag carries. A term the data cannot support is **dropped and the rest renormalise**,
so a key-less run is scored on what it has rather than on a zero it invented.

| term | weight | what it measures |
|---|---|---|
| safety | 25 | both authorities read as revoked, from two sources |
| depth | 20 | pool reserves: $10k → 0, $1M+ → 1 |
| capacity | 15 | market cap per dollar of pool liquidity: 10x → 1, 500x → 0 |
| holders | 15 | wallets holding: 100 → 0, 20,000+ → 1 |
| authenticity | 15 | GeckoTerminal GT score, verified metadata, socials |
| market | 10 | volume against the pool it trades in, and direction |

Penalties (subtract): mint authority live **−25**, freeze authority −15, top-10 ≥ 85% → −20,
≥ 60% → −8, deployer holds ≥ 15% → −15, FDV ≥ 5x circulating → −12, 24h volume ≥ 20x market cap
→ −12, market cap ≥ 500x pool reserves → −10.

Three things are hard flags, whatever the score: `honeypot`, `concentration_extreme` (top-10 ≥ 97%),
and `rug_setup` — **a live mint authority over supply held by few wallets** (top-10 ≥ 85%, or fewer
than 500 holders). A live authority on its own is not a rug: a yield token or a bridged asset keeps
its authority at the issuer, and calling those traps would be the naive read. The trap is the
combination, and the row prints which half of it fired.

Verdicts: `PASS ≥ 68`, `WATCH ≥ 45`, `THIN` below that, `TRAP` for any hard flag.
**A token nobody verified is not a result**: it gets `UNVERIFIED`, no score, and sits in a
separate queue — 385 of the 505 tail tokens in the run above, each one verification call away.

### Why there is no fair-value number

The first version of this model tried to price the tail: market cap against pool liquidity, and
market cap against 24h volume, both fitted on the tail itself. Both were tested before anything
was printed:

```
$ python3 -m radar research
| anchor          | n   | slope b | R²    | median error | verdict |
| 24h volume      | 559 | 0.703   | 0.464 | 2.59x        | rejected — a size effect: small caps trade more, they are not thereby cheap |
| pool liquidity  | 104 | 0.027   | 0.011 | 1.77x        | rejected — market cap per dollar of liquidity spans three orders of magnitude |
```

A number like "$POPPY is worth 13x its cap" would have been invented, and the track's one rule is
that numbers are not invented. So the radar does not claim fair value; it reports what the data
supports, and the command that proves it ships with the code.

---

## How CoinGecko API is used

CoinGecko is not decoration here: the universe, every market figure, and the entire on-chain layer
that the gate decides on come from it.

| endpoint | what the product does with it |
|---|---|
| `GET /coins/list?include_platform=true` | maps all 20,920 coins to their Solana mint address — 6,914 of them have one. Without this there is no link between a CoinGecko row and an on-chain token |
| `GET /coins/markets?category=solana-ecosystem` (pages 1-4) | the universe: price, market cap, rank, 24h volume, 7d/30d moves, FDV, ATH for the Solana board |
| `GET /coins/markets?category=solana-meme-coins` (pages 1-2) | the deeper tail: the meme board reaches tokens the ecosystem board does not |
| `GET /onchain/networks/solana/tokens/{mint}/info` | **the gate's core**: GT score, holder count, top-10 distribution, mint authority, freeze authority, deployer holding, honeypot flag, verified metadata — per shortlisted mint |
| `GET /onchain/networks/solana/tokens/{mint}` | pool reserves (`total_reserve_in_usd`), on-chain FDV and 24h volume — the depth term, the cap/pool ratio and the 2% position all derive from this |
| `GET /search/trending` | marks rows that are already on CoinGecko's trending board |

Every response is written to `data/cache/` with its URL and the moment it arrived, and every
figure on the board can be traced to one of those calls (the drawer prints the endpoint and the
fetch time). Cache keys ignore the API host, so a snapshot captured with an Analyst key replays on
the public tier — that is what makes `--offline` reproducible for a judge with no key.

Client behaviour worth knowing: rate-limit-aware pacing per tier (public ~21s, Analyst 0.15s),
`429` backoff, and a stale answer is preferred over no answer, always marked `source: cache`.

## How Solana is used

1. **The mint link.** `coins/list` gives each CoinGecko id its `platforms.solana` address. Every
   row is keyed by that mint, and every row links to GeckoTerminal and Solscan.
2. **The chain as a second opinion.** For each shortlisted mint the radar calls the Solana
   JSON-RPC `getMultipleAccounts` (jsonParsed, batched 100 mints per call): it reads the supply,
   both authorities and the owning token program straight off the account. `getTokenLargestAccounts`
   is attempted per mint as a third check, and degrades quietly when the public endpoint throttles
   an indexed method.
3. **Disagreement is a signal.** Authorities are kept as three states (live / revoked / unread),
   never as a boolean. If GeckoTerminal says revoked and the chain says live, the row is read as
   live and carries the disagreement as a flag — that is a token to walk away from. A supply
   mismatch over 2% between the two is recorded the same way.
4. **Token-2022** mints (transfer fees/hooks possible) are flagged from the account's owning
   program.

No wallet is connected and no transaction is signed: the Solana integration is on-chain *reads*,
which the entry requires and a reader can verify by pasting a mint into Solscan.

---

## Repository layout

```
radar/            the agent
  cg.py           CoinGecko client: tiers, pacing, cache, provenance ledger
  solana.py       Solana JSON-RPC: batched mint accounts, largest accounts, best-effort
  onchain.py      GeckoTerminal token info + reserves, merged with the chain read
  model.py        the universe, the gate's terms, the score, the verdict
  policy.py       every threshold and weight, loadable from config/policy.json
  agent.py        one scan = perceive → shortlist → verify → decide → remember → report
  brief.py        the Markdown brief
  store.py        SQLite memory and the run-to-run diff
  research.py     the valuation-anchor test that justified the model's restraint
  server.py       dashboard + JSON API (stdlib http.server)
  mcp_server.py   the same tools over MCP stdio
  cli.py          scan | research | memo | status | serve | loop | mcp | export
web/              the dashboard (vanilla JS, no CDN)
data/cache/       captured CoinGecko responses (the snapshot `--offline` replays)
config/policy.json
tests/            35 unit tests, no network
docs/             architecture, demo script, screenshots notes
```

## Configuration

`config/policy.json` tunes the gate without touching code: `tail_rank_min`, market-cap and volume
floors, `shortlist_size` (verification budget), every weight, every penalty, and the verdict
thresholds. `.env.example` lists the environment variables (`COINGECKO_API_KEY`,
`COINGECKO_TIER`, `SOLANA_RPC_URL`, `COINGECKO_MIN_INTERVAL`).

**Never commit a key.** `.gitignore` excludes `.env`, `data/cache/` is data, not credentials, and
no key is ever written into a response, a log, or the board.

## Tests

```bash
python3 -m unittest discover -s tests      # 35 tests, no network, ~0.01s
```

They cover the universe filters, the three-state authority model, the merge rules that decide what
a row may claim, the hard flags, the renormalisation of missing terms, the SQLite diff, the
cache-key rule that lets a paid snapshot replay on the free tier, and the brief's attribution.

## Attribution

Data provided by [CoinGecko](https://www.coingecko.com/en/api). On-chain data provided by
[GeckoTerminal](https://www.geckoterminal.com). Cross-checked against Solana mainnet RPC.
The dashboard and every brief carry this line next to the figures.

## What was built during the hackathon

Everything in this repository was written during the hackathon. An earlier internal prototype of
ours had tried a fair-value model on DefiLlama TVL; it is not part of this project, none of its code
ships here, and what survived from it is a negative result that `python3 -m radar research` now
documents and re-tests on this tail's own data.

## License

MIT — see [LICENSE](LICENSE).
