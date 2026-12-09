# Verify

`verify.py` is an offline check for this bot. It lives at the repo root.
Coinbot has no web UI, so `screenshot` writes a JSON view of a named page
instead of an image. Every command uses a synthetic candle tape and the paper
broker. Nothing in this tool places an order, reads an API key, or opens a
socket to Coinbase.

Run the commands from the repo root, with the virtualenv active if you use one.

## Commands

### seed

Writes a fixed tape, a verify-only config, and a manifest under `var/verify/`.
The tape is the same multi-regime construction the backtest tests use (uptrend,
range, crash, chop, uptrend, squeeze) with pinned seeds. Bar times start at
`1700002800`. `time.time` is frozen during later commands, and the config's
REST and websocket URLs are `mock://verify-offline`.

```bash
python3 verify.py seed
```

```text
seed ok
  mode: verify
  live_trading: false
  network: false
  product: BTC-USD
  bars: 2100
  htf_bars: 175
  start_ts: 1700002800
  end_ts: 1700632500
  candle_sha256: 9ab2d2a98f5c447b931e714646719a4259a04df0c149a206d37d9fafb82abdd3
  manifest: var/verify/manifest.json
```

### run

Replays one flow against that seeded state. An unknown name exits 2 and lists
the flows.

| Flow | What it does |
|---|---|
| `paper` | One paper-trading cycle. `TradingBot.run_once()` walks the tape on `HistoricalBroker` + `PaperBroker`. Positions are left open, the same way `coinbot paper` does not flatten on exit. |
| `backtest` | `Backtester` replays the same tape and flattens at the last price. |
| `regime` | Regime detector only. No orders. |

```bash
python3 verify.py run paper
```

```text
run paper ok
  broker: paper
  live_orders: 0
  network_calls: 0
  bars: 1850
  trades: 61
  open_positions: 1
  ending_equity: 11918.6069540225964254888714
  halted: false
  wrote: var/verify/runs/paper.json
```

```bash
python3 verify.py run backtest
```

```text
run backtest ok
  broker: backtest
  live_orders: 0
  network_calls: 0
  bars: 1850
  trades: 62
  ending_equity: 11908.317861563271
  total_return: 0.19083179
  wrote: var/verify/runs/backtest.json
```

```bash
python3 verify.py run regime
```

```text
run regime ok
  broker: none
  live_orders: 0
  network_calls: 0
  bars_classified: 1899
  final_regime: TRENDING_UP
  final_confidence: 0.99191494
  wrote: var/verify/runs/regime.json
```

```bash
python3 verify.py run live
```

```text
unknown flow 'live'. known flows:
  paper        paper-trade the seeded tape bar by bar (simulated fills, positions left open)
  backtest     replay the seeded tape through the backtester (simulated fills, flattened at the end)
  regime       classify each seeded bar into a market regime (no orders)
```

That exits 2.

### screenshot

Writes `var/verify/snapshots/<page>.json`. There is no dashboard to capture.
`portfolio` and `orders` are projections of the paper run. `report` is a
projection of the backtest. `config` is the seeded file plus the safety flags.
An unknown page exits 2 and lists the pages.

| Page | View |
|---|---|
| `portfolio` | Cash, equity, open positions, halt flag |
| `orders` | Simulated fills and resting orders |
| `config` | Redacted config and the offline flags |
| `report` | Backtest metrics, regime mix, and the cash identity |

```bash
python3 verify.py screenshot portfolio
```

```text
screenshot portfolio ok
  format: json
  reason: coinbot has no web UI; screenshot writes a deterministic JSON view of this page
  wrote: var/verify/snapshots/portfolio.json
```

`var/verify/snapshots/portfolio.json` from that command:

```json
{
  "cash": "10334.9387287916111350888714",
  "ending_equity": "11918.6069540225964254888714",
  "halt_reason": "",
  "halted": false,
  "open_positions": [
    {
      "bars_held": 5,
      "entry_price": "674.88",
      "last_price": "730.24677212",
      "opened_at": 1700631300,
      "product_id": "BTC-USD",
      "regime": "TRENDING_UP",
      "size": "2.16867542",
      "stop_price": "685.276444605465722",
      "strategy": "breakout",
      "take_profit": "741.0733951959006"
    }
  ],
  "page": "portfolio",
  "positions_value": "1583.6682252309852904",
  "product_id": "BTC-USD",
  "quote_currency": "USD",
  "source": "paper",
  "starting_equity": "10000",
  "trade_count": 61
}
```

```bash
python3 verify.py screenshot orders
python3 verify.py screenshot config
python3 verify.py screenshot report
```

Each prints the same `format: json` line and the path it wrote.

### check

Exits 0 when every rule holds, and 1 when any rule is broken. Each broken rule
prints `FAIL <rule>: <reason>`. A passing run looks like this:

```bash
python3 verify.py check
```

```text
PASS seed_present
PASS seed_integrity
PASS seed_matches_baseline
PASS config_valid
PASS verify_offline
PASS risk_guardrails
PASS run_paper_matches_baseline
PASS run_backtest_matches_baseline
PASS run_regime_matches_baseline
PASS snapshot_portfolio_matches_baseline
PASS snapshot_orders_matches_baseline
PASS snapshot_config_matches_baseline
PASS snapshot_report_matches_baseline
PASS no_live_orders
PASS backtest_reconciles
PASS no_crash_entries
PASS timestamps_in_seed_window
17 passed, 0 failed
```

## Rules

| Rule | What it requires |
|---|---|
| `seed_present` | Manifest, config, and both candle files exist |
| `seed_integrity` | Candle and config hashes match the manifest, and the manifest says `mode=verify`, `live_trading=false`, `network=false` |
| `seed_matches_baseline` | `var/verify/manifest.json` matches `verify_baselines/manifest.json` |
| `config_valid` | `Config.load` accepts the seeded file |
| `verify_offline` | `dry_run` is true, credentials are empty, both endpoints are `mock://verify-offline`, shorts are off, the only product is `BTC-USD` |
| `risk_guardrails` | Risk per trade is at most 1%, max drawdown is at most 15% and halts, leverage is 1, orders are limits |
| `run_*_matches_baseline` | Each flow's JSON matches `verify_baselines/runs/` |
| `snapshot_*_matches_baseline` | Each page matches `verify_baselines/snapshots/` |
| `no_live_orders` | Every report has `live_orders=0`, `network_calls=0`, `credentials_used=false`, `dry_run=true`, and a broker of `paper`, `backtest`, or `none` |
| `backtest_reconciles` | `starting equity + trade pnl - fees` equals ending equity within one cent |
| `no_crash_entries` | No trade was entered while the regime was `CRASH` |
| `timestamps_in_seed_window` | Fill and trade times are seeded bar opens, not wall-clock timestamps |

`check` does not call the exchange. It reads the files `seed`, `run`, and
`screenshot` already wrote. Shell variables such as `COINBOT_API_KEY` and
`COINBOT_DRY_RUN` are not applied.

Turning `dry_run` off in `var/verify/config.yaml` fails `verify_offline` and
`seed_integrity`. `run` then refuses before it builds a broker:

```text
error: refusing to run: trading.dry_run is false
```

Changing a committed result fails the matching baseline rule. For example,
editing the paper run's ending equity:

```text
FAIL run_paper_matches_baseline: var/verify/runs/paper.json does not match verify_baselines/runs/paper.json
--- verify_baselines/runs/paper.json
+++ var/verify/runs/paper.json
@@ -6,3 +6,3 @@
   "dry_run": true,
-  "ending_equity": "11918.6069540225964254888714",
+  "ending_equity": "0",
   "fills": [
16 passed, 1 failed
```

## Determinism

The same inputs produce the same files.

- The tape is built with `random.Random` instances at fixed seeds, then
  quantized to 8 decimal places. Those bytes are what `run` loads.
- `time.time` is pinned to `1893456000` for the duration of a flow, so order
  age, daily loss anchors, and "is this bar closed?" do not follow the wall
  clock.
- Reports use sorted JSON keys. Decimals are written exactly. Floats are
  written with 8 digits. Client order ids and `generated_at` are not stored.
- `CoinbaseClient`, `LiveBroker`, and `requests` session sends raise if a flow
  tries to use them.

`var/verify/` is gitignored. The expected manifest, runs, and snapshots are
committed under `verify_baselines/`.

## Tests

```bash
pytest -q tests/test_verify.py
```

The tests run each command twice and compare stdout and file bytes, then
`check`. They also show `check` exiting non-zero when a result is edited, when
`dry_run` is turned off, and when a trade is relabeled `CRASH`.

## Updating baselines

After an intentional strategy or config change, regenerate and replace the
committed files:

```bash
python3 verify.py seed
python3 verify.py run paper
python3 verify.py run backtest
python3 verify.py run regime
python3 verify.py screenshot portfolio
python3 verify.py screenshot orders
python3 verify.py screenshot config
python3 verify.py screenshot report
mkdir -p verify_baselines/runs verify_baselines/snapshots
cp var/verify/manifest.json verify_baselines/manifest.json
cp var/verify/runs/*.json verify_baselines/runs/
cp var/verify/snapshots/*.json verify_baselines/snapshots/
python3 verify.py check
```
