# Screenshots

`screenshots/` holds the four images the submission needs. They are renders of the same page the
server serves (`out/index.html`), captured from the published copy of this repository, so what a
judge sees in the README is what `python3 -m radar serve` shows them.

| file | what it shows |
|---|---|
| `1-board.png` | the whole board: stat strip, verdict chips, the ranked table |
| `2-drawer.png` | one token's drawer: score terms, on-chain facts, 2% position, flags |
| `3-traps.png` | the traps filter: what the gate caught and the reason under each |
| `4-brief.png` | `out/brief.md` — the agent's own brief with its sources |

Regenerate them after a fresh scan:

```bash
python3 -m radar scan --offline      # or a live scan with COINGECKO_API_KEY set
python3 -m radar export              # out/index.html
# then screenshot out/index.html (browser or any tool) into screenshots/
```

The board is a single self-contained HTML file: no server, no network, no build step. Opening it
straight from disk is the fastest way to see the product.
