# AI Trading Room

A multi-agent trading meeting room. A team of LLM roles (analysts, bull and bear
researchers, a trader, risk debaters, a portfolio manager) meets to discuss US
stocks and ETFs. You watch the meeting live in the browser, interrupt it,
question a role or change the decision, and replay it later. Every order goes
through one gateway that enforces hard risk rules in code.

![Meeting room](docs/images/meeting-room.png)

> **This is software, not investment advice.** It is an engineering project and
> makes no claim about returns. LLMs make mistakes, and so can this code. Use it
> at your own risk. Only a fake broker and moomoo paper trading are supported;
> real-money trading is refused.

## What is different about it

- **Models never place orders.** Only the execution step can, and it is code. Hard
  limits (position size, cash, daily loss, drawdown, stale quotes) are checked
  inside the gateway, whatever the meeting decided.
- **Claims need evidence.** An analyst's claim that cites no tool result from the
  meeting is dropped.
- **You are in the meeting.** Speak at any time, address one role with `@`, or
  change the decision before it is sent.
- **It keeps score.** Past calls are scored against SPY, and a coach reviews
  finished meetings and proposes changes for you to approve.
- **Free to try.** The default setup uses scripted roles and a fake broker: no API
  key, no account, no cost.

How it works: [docs/architecture.md](docs/architecture.md). Every setting:
[docs/config-reference.md](docs/config-reference.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Node.js 24.

```
git clone https://github.com/shangyinicolas/ai-trading-room.git
cd ai-trading-room
uv sync
npm --prefix web install
npm --prefix web run build
```

Copy the example settings to `config/local/`, which git ignores:

```bash
# macOS, Linux, Git Bash
mkdir -p config/local
for f in config/*.example.yaml; do cp "$f" "config/local/$(basename "$f" .example.yaml).yaml"; done
cp .env.example .env
```

```powershell
# Windows PowerShell
New-Item -ItemType Directory -Force config/local
Get-ChildItem config/*.example.yaml | ForEach-Object { Copy-Item $_ "config/local/$($_.Name -replace '\.example','')" }
Copy-Item .env.example .env
```

In `.env`, set `AI_TRADER_WEB_PASSWORD` (12 or more characters) and
`AI_TRADER_SESSION_SECRET` (32 or more random characters). Then:

```
uv run python -m backend --embedded-fake-broker
```

Open http://127.0.0.1:8000, log in and start a meeting.

Or use Docker, after the same settings step:
`docker compose --profile sim up -d --build` ([docs/docker.md](docs/docker.md)).

### Next steps

1. **Real models.** Put your own API key in `.env` (Anthropic, OpenAI, Gemini or
   DeepSeek) and set `llm: real` in `config/local/backend.yaml`. This costs money:
   check the prices in `pricing.yaml` and the budgets in `scheduler.yaml` first.
2. **Paper trading.** See [On moomoo paper trading](#on-moomoo-paper-trading).

## Run a meeting without the web page

```
uv run python -m meeting.demo --llm fake NVDA SPY
```

## The web page

`--embedded-fake-broker` runs the fake broker inside the backend; without it the
backend connects to the broker gateway below. For frontend work,
`npm --prefix web run dev` serves the page with hot reload on port 5173 and
proxies the API to port 8000.

To open the page from a phone, publish port 8000 on your tailnet (for example
`tailscale serve --bg 8000`) and add the machine's Tailscale host name to
`allowed_hosts` in `config/local/backend.yaml`; requests for any other host
name are refused.

**Security.** Whoever logs in can start meetings, change risk limits and read
the account. Reach the page only on this machine or through `tailscale serve`
on your own tailnet. Never use `tailscale funnel`, port forwarding or a public
reverse proxy: the page is not built to face the internet.

Logging out only clears the cookie on that device. If a device is lost,
change `AI_TRADER_WEB_PASSWORD` (or `AI_TRADER_SESSION_SECRET`) in `.env` and
restart the backend: every existing session stops working.

After changing backend models the page uses, regenerate its types:

```
uv run python -m backend.schema
npm --prefix web run gen:types
```

## Market data for analysts

Analysts only speak from data they fetched through the data MCP servers
(`market-data`, `fundamentals`, `news`, `risk-status`); a claim that does not
cite a real tool result is dropped. To turn the servers on, copy
`config/data.example.yaml` to `config/local/data.yaml`. Quotes come from moomoo
OpenD when it is running (default `127.0.0.1:11111`) and fall back to yfinance;
fundamentals and news come from yfinance. Without `data.yaml` the backend still
starts, but analysts report themselves absent.

The backend starts the servers as child processes (in-process with
`--embedded-fake-broker`). The demo uses them with `--with-data`:

```
uv run python -m meeting.demo --with-data --llm fake NVDA
```

One server can also be run over stdio for any MCP client:

```
uv run python -m mcp_servers.data market-data
```

## Scheduled meetings

Copy `config/scheduler.example.yaml` to `config/local/scheduler.yaml` and set
`enabled: true` to let the backend start meetings by itself (small-capital
mode, New York times): a full meeting at 8:30 for the day's watchlist (the top
candidates by a rule-based score plus every holding), the queued orders sent
after the 9:30 open, and a lite meeting when a holding moves 3% in a day. Each
job is recorded in `meetings.db`, so a restart never runs it twice, and a job
whose window has passed is recorded as missed rather than run late. When the
daily or monthly LLM budget in the file is reached, no new meeting starts.

### Saving cost

On a quiet morning the 8:30 meeting is replaced by one manager check (about
0.01 USD): holdings and the consideration list are the same as after the last
full meeting and its release, no symbol moved 3% since then, nothing is queued,
no other meeting ran and no earnings are within two days. The manager reads the
moves and the latest headlines and can still call the full meeting; a failed
check always does. A full meeting runs at least every third trading day. The
room shows a line when a morning was quiet. Settings: `quiet_check` in
`scheduler.yaml`.

A role that speaks again in the debate, or calls data tools over several
rounds, rereads its earlier context from Anthropic's prompt cache at about a
tenth of the price; cache writes are recorded at 1.25x input. A provider that
fails three times in a row is paused for 15 minutes: its roles are absent at
once, you get one push notice, and scheduled meetings wait for it if a core
role needs it (`provider_breaker` in `meeting.yaml`).

## Coach and growth page

A coach role reviews the week's finished meetings every Friday after 16:30 New
York time (while the scheduler runs) or whenever you press "Reflect now" on the
growth page. It interviews roles that erred, gives them short lessons that take
effect at the next meeting, and proposes bigger changes (a prompt rewrite, a
model change, adding or removing an analyst) that wait for your approval on the
growth page. Lessons are capped per role and expire when the coach stops
confirming them; a rewrite may not drop the shared rules or grow more than 20%.
The settings are the `reflection` block of `meeting.yaml`.

An existing `config/local/roles.yaml` has no coach yet: copy the `coach` entry
from `config/roles.example.yaml`. A reflection makes about two coach calls plus
two to four per interview (roughly 0.2 to 0.5 USD with Sonnet and three
interviews); the daily and monthly budgets apply to it.

## Run the guard

The guard protects positions without an LLM: stop-loss at entry - 2 ATR and
take-profit at entry + 3 ATR, closing everything after a drawdown halt,
closing inverse ETFs after 5 trading days, and cutting inverse ETFs back when
they outweigh the longs. It only sells, through the broker gateway with
`source=guard`, so every order passes the same hard risk checks. Start the
broker gateway first, copy `config/guard.example.yaml` to
`config/local/guard.yaml`, then:

```
uv run python -m guard
```

With `config/local/data.yaml` it starts a market-data child for ATR; without
it, stops and take-profits stay unset but the other rules still work.

## Push notifications

Set `PUSHPLUS_TOKEN` (WeChat via pushplus.plus) and optionally
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (backup) in `.env`. The guard
pushes fills, rejections, halts, the STOP file, guard sells and lost broker
connections; the scheduler pushes missed meetings and a reached LLM budget.
Messages carry only symbol, side, quantity, price and event type, never
account numbers or balances. Without tokens, notices are only logged.

## Run the broker gateway (fake broker)

Set `BROKER_TRADING_TOKEN` in `.env` (32+ random characters) first: the trading
endpoint answers only the backend and the guard, which send it.

```
uv run python -m mcp_servers.broker
```

### On moomoo paper trading

Start moomoo OpenD and log in, then in `config/local/broker.yaml` set
`adapter: moomoo` and the `moomoo` section (see the example file). Only the
paper environment (`trd_env: SIMULATE`) is accepted.

`virtual_capital_usd` picks what the system trades with:

1. `null`: the whole moomoo account. Positions are sized and the circuit
   breakers watch the account's total assets in USD (cash in other currencies
   included). Deposits and withdrawals are not gains or losses: where moomoo
   reports them (`get_acc_cash_flow`, not available on paper accounts) the
   broker records them by itself; otherwise record them with the `cash-flow`
   command below.
2. A number: a virtual ledger of that much USD. Cash and positions for every
   risk check come from the system's own fills, not from the account's
   balance; anything else held in the account is ignored.

It serves a read-only MCP endpoint and a trading MCP endpoint on `127.0.0.1`
only. On Windows, `launcher/ai-trader.bat` starts OpenD, the gateway, the guard
and the backend together.

### Operator commands

A drawdown halt stops buying until you clear it by hand. With the broker
stopped, run `uv run python -m mcp_servers.broker clear-drawdown`; the next
start lifts the halt and restarts the peak from current equity. When the
broker cannot report deposits itself (moomoo paper, or the fake broker run by
hand), record a
deposit or withdrawal the same way with
`uv run python -m mcp_servers.broker cash-flow 500` (negative for a
withdrawal), so the move is not read as a gain or loss. On a broker that
reports them (moomoo outside paper trading) the command is refused, since it
would count the flow twice. With a virtual ledger, change
`virtual_capital_usd` instead; the broker records the difference at its start.
Switching between the ledger and the whole account restarts the breakers'
baseline and peak from the new equity at the next start.

## Data and terms

The software fetches data from services you choose; none of that data is included
here. Check that your use is allowed by their terms: moomoo's API and market data
agreements, Yahoo's terms for data read through yfinance (meant for personal use),
and those of the news sources and LLM providers you turn on.

This project is not affiliated with or endorsed by moomoo, Yahoo, TradingView or
any model provider.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Licensed
under [Apache-2.0](LICENSE); third-party notices are in [NOTICE](NOTICE).
