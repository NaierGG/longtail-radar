/* LongTail Radar — the dashboard. Vanilla JS, no build step, no CDN.
 *
 * Data comes from window.RADAR_DATA (a self-contained export) or /api/board.json (the server).
 * Every figure it prints is a field of the run report, and the drawer prints which endpoint it came
 * from, so the page cannot show a number the report does not hold.
 */
(function () {
  "use strict";

  const money = (v) => {
    if (v === null || v === undefined) return "—";
    if (v >= 1e9) return "$" + (v / 1e9).toFixed(2) + "B";
    if (v >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
    if (v >= 1e3) return "$" + Math.round(v / 1e3) + "k";
    return "$" + Math.round(v);
  };
  const times = (v, d = 0) => (v === null || v === undefined ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: d }) + "x");
  const pct = (v, d = 1) => (v === null || v === undefined ? "—" : (v > 0 ? "+" : "") + v.toFixed(d) + "%");
  const num = (v) => (v === null || v === undefined ? "—" : v.toLocaleString());
  const esc = (s) => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const authClass = (v) => (v === "revoked" ? "revoked" : v ? "live" : "unknown");
  const authText = (v) => (v === "revoked" ? "revoked" : v ? "LIVE" : "unread");

  let report = null;
  let filter = "SCREENED";
  let sort = "score";
  let query = "";

  function load() {
    if (window.RADAR_DATA) return Promise.resolve(window.RADAR_DATA);
    return fetch("api/board.json", { cache: "no-store" }).then((r) => {
      if (!r.ok) throw new Error("board not found: run `python -m radar scan` first");
      return r.json();
    });
  }

  function renderHeader() {
    const u = report.universe;
    const when = new Date(report.finished_at);
    document.getElementById("runmeta").innerHTML =
      "<b>run " + esc(report.run_id || "—") + "</b> · " + esc(when.toISOString().replace("T", " ").slice(0, 16)) + " UTC" +
      " · mode <b>" + esc(report.mode) + "</b>";

    const v = report.model.verdicts || {};
    const stats = [
      { k: "tokens screened", v: num(u.tokens), s: "CoinGecko solana boards" },
      { k: "in the long tail", v: num(u.tail), s: "rank ≥ " + report.model.policy.tail_rank_min + " or unranked" },
      { k: "verified on chain", v: num(u.verified), s: "CoinGecko + Solana RPC" },
      { k: "pass", v: num(v.PASS || 0), s: "cleared the gate", cls: "pass" },
      { k: "traps", v: num(v.TRAP || 0), s: "hard flag", cls: "trap" },
      { k: "not screened", v: num(v.UNVERIFIED || 0), s: "outside the budget", cls: "queued" }
    ];
    document.getElementById("stats").innerHTML = stats
      .map((s) => '<div class="stat ' + (s.cls || "") + '"><div class="k">' + s.k + '</div><div class="v">' + s.v +
        '</div><div class="s">' + s.s + "</div></div>")
      .join("");
  }

  function renderChips() {
    const v = report.model.verdicts || {};
    const defs = [
      ["SCREENED", "screened", (v.PASS || 0) + (v.WATCH || 0) + (v.THIN || 0) + (v.TRAP || 0)],
      ["PASS", "pass", v.PASS || 0],
      ["WATCH", "watch", v.WATCH || 0],
      ["TRAP", "traps", v.TRAP || 0],
      ["ALL", "all", report.rows.length]
    ];
    document.getElementById("chips").innerHTML = defs
      .map(([id, label, n]) => '<span class="chip" data-on="' + (filter === id ? 1 : 0) + '" data-filter="' + id + '">' +
        label + " " + n + "</span>")
      .join("");
    document.querySelectorAll(".chip").forEach((el) => {
      el.onclick = () => {
        filter = el.dataset.filter;
        renderChips();
        renderRows();
      };
    });
  }

  function matches(row) {
    if (filter === "SCREENED" && row.verdict === "UNVERIFIED") return false;
    if (filter === "ALL") return true;
    if (filter === "SCREENED") return true;
    return row.verdict === filter;
  }

  function searched(row) {
    if (!query) return true;
    const q = query.toLowerCase();
    return (row.symbol + " " + row.name + " " + (row.mint || "") + " " + row.coin_id).toLowerCase().includes(q);
  }

  function sortRows(rows) {
    const key = {
      score: (r) => [-(r.score === null ? -1 : r.score), r.rank],
      depth: (r) => [-(r.onchain.reserve_usd || 0)],
      capacity: (r) => [-(r.capacity_usd || 0)],
      cap: (r) => [-r.market_cap],
      holders: (r) => [-(r.onchain.holders || 0)],
      risk: (r) => [-((r.flags || []).filter((f) => f.severity !== "info").length), -(r.score || 0)]
    }[sort];
    return rows.slice().sort((a, b) => {
      const ka = key(a), kb = key(b);
      for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] - kb[i];
      return a.symbol.localeCompare(b.symbol);
    });
  }

  function renderRows() {
    const rows = sortRows(report.rows.filter((r) => matches(r) && searched(r)));
    document.getElementById("empty").hidden = rows.length > 0;
    document.getElementById("rows").innerHTML = rows
      .map((r) => {
        const o = r.onchain || {};
        const score = r.score === null ? "—" : r.score.toFixed(1);
        const bar = r.score === null ? 0 : Math.max(2, Math.min(100, r.score));
        return (
          '<tr class="row" data-id="' + esc(r.coin_id) + '">' +
          '<td class="num rank">' + r.rank + "</td>" +
          '<td><div class="tok">' + (r.image ? '<img src="' + esc(r.image) + '" alt="" loading="lazy" />' : "") +
            '<div><div class="sym">' + esc(r.symbol) + "</div>" +
            (r.name.toLowerCase() === r.symbol.toLowerCase() ? "" : '<div class="nm">' + esc(r.name) + "</div>") +
            "</div></div></td>" +
          '<td><span class="pill ' + r.verdict + '">' + r.verdict + "</span></td>" +
          '<td class="num"><span class="score">' + (r.trending ? '<span class="dim" title="on CoinGecko trending">▲</span>' : "") +
            '<span class="bar" style="--p:' + bar + '%"></span><span class="n">' + score + "</span></span></td>" +
          '<td class="num">' + money(r.market_cap) + "</td>" +
          '<td class="num">' + money(o.reserve_usd) + "</td>" +
          '<td class="num ' + (r.cap_to_reserve && r.cap_to_reserve > 500 ? "warn" : "dim") + '">' + times(r.cap_to_reserve) + "</td>" +
          '<td class="num">' + num(o.holders) + "</td>" +
          '<td class="num ' + (o.top10_share >= 80 ? "warn" : "dim") + '">' + (o.top10_share === null || o.top10_share === undefined ? "—" : o.top10_share.toFixed(0) + "%") + "</td>" +
          '<td><span class="auth ' + authClass(o.mint_authority) + '">' + authText(o.mint_authority) + "</span></td>" +
          '<td class="num">' + money(r.capacity_usd) + "</td>" +
          "</tr>"
        );
      })
      .join("");
    document.querySelectorAll("tr.row").forEach((tr) => {
      tr.onclick = () => openDrawer(tr.dataset.id);
    });
  }

  function renderQueued() {
    const queued = report.rows.filter((r) => r.verdict === "UNVERIFIED");
    document.getElementById("queuedcount").textContent = num(queued.length);
    document.getElementById("queuedrows").innerHTML = queued
      .slice(0, 120)
      .map((r) => '<div class="qitem"><b>' + esc(r.symbol) + "</b><span>" + money(r.market_cap) + "</span></div>")
      .join("");
  }

  function termBars(row) {
    const labels = { safety: "safety", depth: "pool depth", capacity: "cap/pool", holders: "holders", authenticity: "authenticity", market: "market" };
    return (
      '<div class="terms">' +
      Object.keys(labels)
        .map((k) => {
          const v = row.terms ? row.terms[k] : null;
          const w = v === null || v === undefined ? 0 : Math.round(v * 100);
          return '<div class="term"><span>' + labels[k] + '</span><span class="tbar"><span style="width:' + w + '%"></span></span><span>' +
            (v === null || v === undefined ? "n/a" : w + "%") + "</span></div>";
        })
        .join("") +
      "</div>"
    );
  }

  function openDrawer(id) {
    const r = report.rows.find((x) => x.coin_id === id);
    if (!r) return;
    const o = r.onchain || {};
    const facts = [
      ["market cap", money(r.market_cap)],
      ["24h volume", money(r.volume_24h)],
      ["pool reserves", money(o.reserve_usd)],
      ["cap / pool", times(r.cap_to_reserve, 1)],
      ["holders", num(o.holders)],
      ["top-10 accounts", o.top10_share === null || o.top10_share === undefined ? "—" : o.top10_share.toFixed(1) + "%"],
      ["GT score", o.gt_score === null || o.gt_score === undefined ? "—" : o.gt_score.toFixed(1) + " / 100"],
      ["2% position", r.capacity_usd ? money(r.capacity_usd) : "—"],
      ["days of volume in pool", r.cover_days === null || r.cover_days === undefined ? "—" : r.cover_days.toFixed(1)],
      ["market rank", r.market_cap_rank ? "#" + r.market_cap_rank : "unranked"],
      ["mint authority", authText(o.mint_authority)],
      ["freeze authority", authText(o.freeze_authority)],
      ["24h / 7d / 30d", pct(r.change_24h) + " · " + pct(r.change_7d) + " · " + pct(r.change_30d)],
      ["deployer holding", o.developer_holding === null || o.developer_holding === undefined ? "—" : o.developer_holding.toFixed(1) + "%"]
    ];
    const flags = (r.flags || [])
      .map((f) => '<div class="flag ' + f.severity + '">' + esc(f.text) + "</div>")
      .join("");
    const checks = (o.checks || []).map((c) => '<div class="flag info">' + esc(c) + "</div>").join("");
    document.getElementById("drawerbody").innerHTML =
      '<span class="pill ' + r.verdict + '">' + r.verdict + "</span>" +
      "<h2 style=\"margin-top:10px\">$" + esc(r.symbol) + "</h2>" +
      '<div class="sub">' + esc(r.name) + " · score " + (r.score === null ? "—" : r.score.toFixed(1)) + " · penalties −" + (r.penalties || 0) + "</div>" +
      termBars(r) +
      '<div class="grid">' + facts.map(([k, v]) => '<div class="f"><div class="k">' + k + '</div><div class="v">' + v + "</div></div>").join("") + "</div>" +
      (flags || checks ? '<div class="flags">' + flags + checks + "</div>" : "") +
      '<div class="f"><div class="k">mint</div><div class="mint">' + esc(r.mint) + "</div></div>" +
      '<div class="links">' +
        '<a href="' + r.links.coingecko + '" target="_blank" rel="noopener">CoinGecko ↗</a>' +
        '<a href="' + r.links.geckoterminal + '" target="_blank" rel="noopener">GeckoTerminal ↗</a>' +
        '<a href="' + r.links.solscan + '" target="_blank" rel="noopener">Solscan ↗</a>' +
      "</div>" +
      '<div class="src">market row: ' + esc(r.sources.market) + " · mint address: " + esc(r.sources.mint) +
        "<br />on-chain: " + esc(o.fetched_at || "not read this run") + (o.error ? " (" + esc(o.error) + ")" : "") +
        "<br />data provided by CoinGecko and GeckoTerminal, cross-checked against Solana mainnet RPC</div>";
    document.getElementById("drawer").hidden = false;
  }

  function noFairValue() {
    const anchors = (report && report.anchors) || [];
    if (!anchors.length) {
      return "No fair-value is printed: both valuation anchors were fitted on this tail and neither held. `python -m radar research` re-runs the test.";
    }
    const bits = anchors.map((a) => a.anchor + " R² " + a.r2.toFixed(2) + " (n=" + a.n + ")").join(", ");
    return "No fair-value is printed: both valuation anchors were fitted on this tail and both failed — " + bits + ". `python -m radar research` re-runs the test.";
  }

  function renderMethod() {
    const w = report.model.weights;
    const parts = Object.keys(w).map((k) => k + " " + w[k]);
    document.getElementById("method").innerHTML =
      "score = Σ(term × weight) / Σ(weights) × 100 − penalties, over " + parts.join(" · ") +
      ". Terms without data are dropped and the rest renormalise.<br />" +
      noFairValue() + "<br />" +
      "2% position = 1% of pool reserves, the order size a constant-product pool absorbs for roughly 2% price impact.";
  }

  load()
    .then((data) => {
      report = data;
      renderHeader();
      renderChips();
      renderRows();
      renderQueued();
      renderMethod();
      document.getElementById("search").oninput = (e) => {
        query = e.target.value.trim();
        renderRows();
      };
      document.getElementById("sort").onchange = (e) => {
        sort = e.target.value;
        renderRows();
      };
      document.getElementById("close").onclick = () => (document.getElementById("drawer").hidden = true);
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") document.getElementById("drawer").hidden = true;
      });
    })
    .catch((err) => {
      document.getElementById("runmeta").textContent = String(err.message || err);
      document.getElementById("empty").hidden = false;
      document.getElementById("empty").textContent = "No board yet — run `python -m radar scan`.";
    });
})();
