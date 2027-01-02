# AI Trading Room

[![CI](https://github.com/shangyinicolas/ai-trading-room/actions/workflows/ci.yml/badge.svg)](https://github.com/shangyinicolas/ai-trading-room/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

**Thirteen AI roles argue about a stock. You sit at the table. Code has the last word.**

Analysts, bull and bear researchers, a trader, risk debaters and a portfolio
manager hold a meeting on US stocks and ETFs. You watch it live, interrupt it,
question a role or change the decision, and replay it later. Every order goes
through one gateway that enforces hard risk rules in code.

**[▶ Watch a meeting in your browser](https://shangyinicolas.github.io/ai-trading-room/)**:
one minute, nothing to install.

[![A demo meeting, from the analysts' reports to the order](docs/images/demo.gif)](https://shangyinicolas.github.io/ai-trading-room/)

<sub>The free demo, sped up: scripted roles and a fake broker, with real daily prices.
No model was called. The demo's buy rule is there to show the flow and is not a
strategy.</sub>

[Online demo](https://shangyinicolas.github.io/ai-trading-room/) · [Desktop app](#desktop-app) · [Quick start](#quick-start) · [Guide](docs/guide.md) ·
[Architecture](docs/architecture.md) · [Config reference](docs/config-reference.md)

> **This is software, not investment advice.** It is an engineering project and
> makes no claim about returns. LLMs make mistakes, and so can this code. It can
> trade a fake broker, a moomoo paper account or, if you turn it on, a **real
> moomoo account, where you can lose money**. Real-money support is experimental
> and off by default. Use it at your own risk.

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
- **See what you made.** The P&L page shows the total after AI cost and what each
  symbol gained or lost, down to every fill.
- **Mix models.** Give each role its own model from Anthropic, OpenAI, Gemini or
  DeepSeek, with daily and monthly budgets.
- **Free to try.** The default setup uses scripted roles and a fake broker: no API
  key, no account, no cost.
- **Grows with you.** Start with the free demo, move to moomoo paper trading, and
  connect a real moomoo account when you decide to. The same risk checks apply at
  every step.

## See it

**Opinion river**: how data became claims, claims became a debate, and the debate
became a decision.

![Opinion river](docs/images/opinion-river.png)

| Meeting room | Mind sphere |
| --- | --- |
| ![Meeting room](docs/images/meeting-room.png) | ![Mind sphere](docs/images/mind-sphere.png) |
| Who is speaking, the agenda and the live transcript | Every role, claim and data source on a radar you can replay |

## How a meeting runs

```mermaid
flowchart LR
  data[(Market data<br/>news, fundamentals)] --> analysts[Analysts<br/>report with sources]
  analysts --> debate[Bull and bear<br/>debate]
  debate --> trader[Trader<br/>proposes]
  trader --> risk[Risk debate]
  risk --> pm[Portfolio manager<br/>decides]
  pm --> gate{{Gateway<br/>hard limits in code}}
  gate --> broker[(Broker<br/>fake, paper or real)]
  you([You]) -. interrupt, ask, change .-> debate
  you -.-> pm
```

Outside meetings, a rule-only **guard** watches stops, a **news monitor** can call
a meeting, a **strategy library** of nine public rules keeps a shadow ledger, and a
**coach** reviews the week. Details: [docs/architecture.md](docs/architecture.md).

## Desktop app

An installer for Windows and macOS: no Python, no terminal, no browser. Get it from
the [latest release](https://github.com/shangyinicolas/ai-trading-room/releases/latest).

| System | File |
| --- | --- |
| Windows 10 or 11 | `...-windows-setup.exe` |
| Mac with Apple silicon, macOS 15 or newer | `...-mac-apple-silicon.dmg` |
| Mac with Intel, macOS 15 or newer | `...-mac-intel.dmg` |

The installers are not signed, so the system warns about an unknown developer the
first time. How to open them, and where the app keeps its files:
[Desktop app guide](docs/desktop.md).

## Quick start

To run it from source, you need [uv](https://docs.astral.sh/uv/) and Node.js 24.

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

Open http://127.0.0.1:8000, log in and start a meeting on `NVDA` and `QQQ`. The
roles are scripted, so this costs nothing.

Or use Docker, after the same settings step:
`docker compose --profile sim up -d --build` ([docs/docker.md](docs/docker.md)).

### Next steps

1. **Real models.** Put your own API key in `.env` (Anthropic, OpenAI, Gemini or
   DeepSeek) and set `llm: real` in `config/local/backend.yaml`. This costs money:
   check the prices in `pricing.yaml` and the budgets in `scheduler.yaml` first.
2. **Paper trading.** See [On moomoo paper trading](docs/guide.md#on-moomoo-paper-trading).
3. **Real account (experimental).** When paper trading does what you expect, see
   [On a real moomoo account](docs/guide.md#on-a-real-moomoo-account).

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
