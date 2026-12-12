"""Memory: what the radar said last time, so this time it can say what changed.

A screening agent that cannot remember is a screenshot. Every run lands in SQLite with its
model, its policy and its provenance, and the next run diffs against it.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    universe INTEGER NOT NULL,
    tail INTEGER NOT NULL,
    verified INTEGER NOT NULL,
    model_json TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    report_path TEXT
);
CREATE TABLE IF NOT EXISTS rows (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    rank INTEGER NOT NULL,
    coin_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    mint TEXT,
    score REAL,
    verdict TEXT NOT NULL,
    market_cap REAL NOT NULL,
    volume REAL NOT NULL,
    reserve_usd REAL,
    holders INTEGER,
    flags_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, coin_id)
);
CREATE INDEX IF NOT EXISTS rows_coin ON rows(coin_id);
"""


@dataclass
class RunSummary:
    run_id: int
    started_at: str
    finished_at: str
    mode: str
    universe: int
    tail: int
    verified: int
    report_path: str | None
    policy_json: str = "{}"


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    # ------------------------------------------------------------------ write

    def save_run(self, run: dict, rows: list[dict]) -> int:
        with self._connect() as db:
            cursor = db.execute(
                """INSERT INTO runs (started_at, finished_at, mode, universe, tail, verified,
                                     model_json, policy_json, provenance_json, report_path)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run["started_at"],
                    run["finished_at"],
                    run["mode"],
                    run["universe"]["tokens"],
                    run["universe"]["tail"],
                    run["universe"]["verified"],
                    json.dumps(run["model"]),
                    json.dumps(run["model"]["policy"]),
                    json.dumps(run["provenance"]),
                    run.get("report_path"),
                ),
            )
            run_id = int(cursor.lastrowid)
            db.executemany(
                """INSERT OR REPLACE INTO rows (run_id, rank, coin_id, symbol, mint, score, verdict,
                                               market_cap, volume, reserve_usd, holders, flags_json, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        run_id,
                        row["rank"],
                        row["coin_id"],
                        row["symbol"],
                        row["mint"],
                        row["score"],
                        row["verdict"],
                        row["market_cap"],
                        row["volume_24h"],
                        row["onchain"].get("reserve_usd"),
                        row["onchain"].get("holders"),
                        json.dumps(row["flags"]),
                        json.dumps(row),
                    )
                    for row in rows
                ],
            )
            return run_id

    def attach_report(self, run_id: int, path: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE runs SET report_path = ? WHERE id = ?", (path, run_id))

    # ------------------------------------------------------------------- read

    def last_run(self, before: int | None = None) -> RunSummary | None:
        query = "SELECT * FROM runs"
        params: tuple = ()
        if before is not None:
            query += " WHERE id < ?"
            params = (before,)
        query += " ORDER BY id DESC LIMIT 1"
        with self._connect() as db:
            row = db.execute(query, params).fetchone()
        return RunSummary(
            run_id=row["id"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            mode=row["mode"],
            universe=row["universe"],
            tail=row["tail"],
            verified=row["verified"],
            report_path=row["report_path"],
            policy_json=row["policy_json"],
        ) if row else None

    def rows_for(self, run_id: int, limit: int | None = None) -> list[dict]:
        query = "SELECT payload_json FROM rows WHERE run_id = ? ORDER BY rank"
        params: list = [run_id]
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connect() as db:
            return [json.loads(r["payload_json"]) for r in db.execute(query, params)]

    def history(self, coin_id: str, limit: int = 10) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT run_id, rank, score, verdict, market_cap, volume, reserve_usd, payload_json
                   FROM rows WHERE coin_id = ? ORDER BY run_id DESC LIMIT ?""",
                (coin_id, limit),
            ).fetchall()
        return [
            {
                "run_id": r["run_id"],
                "rank": r["rank"],
                "score": r["score"],
                "verdict": r["verdict"],
                "reserve_usd": r["reserve_usd"],
                "market_cap": r["market_cap"],
                "volume_24h": r["volume"],
            }
            for r in rows
        ]

    def run_count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"])


def diff(previous: list[dict], current: list[dict], *, top: int = 30, score_move: float = 10.0) -> dict:
    """What this run says that the last one did not."""
    before = {row["coin_id"]: row for row in previous}
    seen_before = set(before)
    new_entries: list[dict] = []
    movers: list[dict] = []
    flipped: list[dict] = []
    for row in current[:top]:
        old = before.get(row["coin_id"])
        if old is None:
            if seen_before:  # only meaningful once there is a previous run
                new_entries.append({"coin_id": row["coin_id"], "symbol": row["symbol"],
                                    "score": row["score"], "rank": row["rank"]})
            continue
        if row["score"] is None or old["score"] is None:
            # One side was unscreened: a score move is not defined, only the verdict change is.
            if old["verdict"] != row["verdict"]:
                flipped.append({"coin_id": row["coin_id"], "symbol": row["symbol"], "from": old["verdict"],
                                "to": row["verdict"], "score": row["score"]})
            continue
        delta = round(row["score"] - old["score"], 1)
        if abs(delta) >= score_move:
            movers.append({"coin_id": row["coin_id"], "symbol": row["symbol"], "from": old["score"],
                           "to": row["score"], "delta": delta, "rank": row["rank"], "rank_before": old["rank"]})
        if old["verdict"] != row["verdict"]:
            flipped.append({"coin_id": row["coin_id"], "symbol": row["symbol"], "from": old["verdict"],
                            "to": row["verdict"], "score": row["score"]})
    dropped = [
        {"coin_id": r["coin_id"], "symbol": r["symbol"], "verdict": r["verdict"], "rank": r["rank"],
         "score": r["score"]}
        for r in previous[:top]
        if r["coin_id"] not in {row["coin_id"] for row in current}
    ]
    movers.sort(key=lambda m: -abs(m["delta"]))
    return {
        "has_previous": bool(previous),
        "new_entries": new_entries[:10],
        "movers": movers[:10],
        "verdict_changes": flipped[:10],
        "dropped": dropped[:10],
    }
