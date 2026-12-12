# Demo script — 3 minutes

Record at 1440×900, browser at 100% zoom, dark room. Every number spoken in this script is on the
screen in the run it comes from; nothing is read out that the board does not show.

## 0:00–0:20 — the problem, with one number

> "CoinGecko tracks 20,920 coins. Its front page shows about 300. Everything below that line is
> where a person loses money fastest: a token with $60M of market cap and $47,000 in its pools, or
> one where ten accounts hold 98% of supply. Nobody screens that."

## 0:20–0:50 — the board

Open `out/index.html` (or `http://127.0.0.1:8787`).

- Point at the stat strip: **391 tokens screened · 346 in the tail · 120 verified on chain · 38 pass · 28 traps**.
- "One run. CoinGecko's Solana boards, every token below rank 300 of 20,920 — 346 of them — and 120
  verified mint by mint."

## 0:50–1:30 — a token that passed

Click the first row (STONK).

- Score 95.1: six terms, each shown as a bar — safety, pool depth, cap per pool dollar, holders,
  authenticity, market.
- Pool depth $2.46M against $41M cap (16.8x); 117,898 holders; top-10 21%.
- **"Mint authority revoked — read twice: GeckoTerminal says revoked, the Solana RPC says revoked."**
- **"A position of about $24,640 is what the pool absorbs for roughly 2% price impact"** — point at
  the 2% position figure. "That is the number nobody else gives you: how much you can actually put in."

## 1:30–2:00 — a token it caught

Close the drawer. Click the **traps** chip, open the first row.

> "Ten accounts hold 100% of supply. Market cap $38.9M, pools $96,000. The gate does not score it;
> it stops at a hard flag. 28 rows in this run ended here, each with the reason printed."

## 2:00–2:30 — it remembers, and it works for agents

- `python3 -m radar status` → the run count and the last run.
- `python3 -m radar brief` equivalent: open `out/brief.md` — "What changed since the last run",
  "Passed the gate", "Caught, and why", sources at the bottom.
- Switch to a terminal running an MCP client (Claude Desktop / Claude Code):
  `claude mcp add longtail -- python3 -m radar mcp`, then ask:
  **"Which tail tokens passed the gate this week, and how big a position can I take?"**
  The tool returns rows with the run time and the endpoint each figure came from.

## 2:30–2:50 — why you can trust the numbers

- `python3 -m radar research` — the two valuation anchors, R² 0.46 and 0.011, both rejected.
  > "We tried to price the tail. It doesn't hold, so the product doesn't print a fair value. The
  > command that proves it ships with the code."
- Point at the footer: "Data provided by CoinGecko. On-chain data provided by GeckoTerminal.
  Cross-checked against Solana mainnet RPC."

## 2:50–3:00 — close

> "LongTail Radar. It screens the part of Solana nobody screens, tells you how big a position the
> pool can take, and refuses to print a number it cannot trace. Runs on Python's standard library,
> no key needed to reproduce the board you just saw."

---

## Recording checklist

- [ ] `python3 -m radar scan --offline` fresh (so the timestamp on screen is today's)
- [ ] `python3 -m radar export` (or `serve`) and reload the page
- [ ] Terminal font ≥ 14pt, no other windows
- [ ] Nothing typed that shows a key; `.env` stays closed
- [ ] Final file under 3:00, uploaded to YouTube (unlisted→public link) or Loom
