# iShares stock monitor

A personal screen that runs once a day, scores about 1,100 US and European stocks
(S&P 500 and STOXX 600) on five factors (chart, macro, politics, fundamentals,
income) and shows a ranked shortlist with reasons in a local web dashboard.
It produces ideas, not orders. This is not investment advice.

## Run

Needs [uv](https://docs.astral.sh/uv/).

```sh
uv run python -m monitor.run                 # one daily run, writes web/data/
python -m http.server -d web 8000            # then open http://localhost:8000
uv run pytest
```

The first run downloads ten years of prices and all fundamentals and computes the
backtest history; expect it to take well over half an hour. Later runs reuse the
cache in `data/cache.db`.

## Claude Code

News scoring and theses run through the Claude Code CLI (`claude -p`, no tools)
and count against your Claude subscription. Install it and log in once (run
`claude`, then `/login`); no API key is used. If it is missing, logged out, rate
limited or too slow, the rest of the run still works and the dashboard marks
politics and thesis as stale or sample.

## Daily run at 07:00 (systemd user timer)

The units in `systemd/` expect the project in `~/Projects/iShares` and `uv` and
`claude` in `/home/linuxbrew/.linuxbrew/bin`; edit the service file if not.

```sh
mkdir -p data ~/.config/systemd/user
cp systemd/stock-monitor.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now stock-monitor.timer
```

A run missed while the machine was off is made up at the next start. To run
without being logged in: `loginctl enable-linger $USER`.

- Log: `data/monitor.log`
- Status: `systemctl --user status stock-monitor`, `systemctl --user list-timers`
- Exit status is non-zero if nothing could be written or a module crashed. A
  failed data source does not fail the run: the last good value is used and the
  source is listed in the dashboard's "stale" notice.

## Files

- `web/data/latest.json`, `web/data/series/`, `web/data/backtest.json`: what the
  dashboard reads
- `data/history/YYYY-MM-DD.json`: every day's `latest.json`
- `CONTRACTS.md`: module interfaces and file formats
- `IMPLEMENTATION.md`: the plan and its decisions

The STOXX 600 member list comes from an ETF holdings file licensed for personal
use only; do not republish it.
