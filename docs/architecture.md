# Architecture

## Processes

| Process | Start | Job |
| --- | --- | --- |
| Backend | `python -m backend` | Web page and API, meeting runner, scheduler, news monitor, coach |
| Broker gateway | `python -m mcp_servers.broker` | The only process that talks to a broker. Hard risk checks, order state |
| Guard | `python -m guard` | Stops, take-profits and forced exits by rule, with no LLM |
| Data servers | started by the backend | Read-only MCP tools for prices, fundamentals, news and risk status |

With `--embedded-fake-broker` the backend runs a fake broker in its own process,
so a trial needs only that one.

```mermaid
flowchart LR
  page[Web page] <--> backend[Backend: meetings, scheduler]
  backend --> llm[LLM providers]
  backend --> data[Data MCP servers]
  backend -- "execution role (code)" --> gateway
  guard[Guard: rules only] -- reduce only --> gateway[Broker gateway: hard risk checks]
  gateway --> broker[Fake broker, moomoo paper or moomoo real]
```

## A meeting

`config/meeting.yaml` lists the stages of each kind of meeting; the code of a
stage is in `meeting/stages.py`. A full meeting runs roughly like this:

1. The manager opens, with the market state and the day's symbols.
2. Analysts report. Each claim must cite a tool result from this meeting, or it
   is dropped (`meeting/grounding.py`).
3. Bull and bear researchers debate, and the research manager sums up.
4. The trader proposes, and the risk debaters argue about the size.
5. The portfolio manager decides, with a rating and a target weight.
6. The manager reports. The user can still object or change the decision.
7. The execution role, which is code, turns the weight into an order.

The user can speak at any time: an inbox is read before every stage. Every event
is stored before it is shown, so a replay shows what was shown live, and an
interrupted meeting can resume.

Not every role attends every meeting. Core roles always do, and the manager
calls others in when the material needs them, which saves cost.

## Why orders are safe from the model

- LLM roles have no order tools. Startup fails if a role is given one.
- `mcp_servers/broker/risk.py` checks every order: position and cash limits,
  daily loss and drawdown halts, price deviation, quote age, earnings blackout
  and cooldown after a stop. The LLM's text is not an input to it.
- Anything missing, stale or unclear is a rejection.
- Each order has a decision id, so a retry cannot send it twice. An order whose
  outcome is unknown is reconciled with the broker, never blindly resent.
- The guard may only reduce positions, through the same gateway.
- Creating the `STOP` file blocks new positions.
- Real money is off by default. It is turned on only in the file, needs a named
  account, and never shares a trading database with another account.

## Data

Each SQLite file has one writer: `meetings.db` (backend), `trading.db` (gateway)
and `guard.db` (guard). All are under `data/`, which git ignores.

## Folders

- `meeting/`: stages, prompts assembly, LLM clients, event store
- `mcp_servers/broker/`, `sizing/`, `guard/`: orders, risk and exits
- `mcp_servers/data/`: market data tools
- `scheduler/`, `newswatch/`, `notify/`: timed meetings, news triggers, push
- `reflection/`, `trackrecord/`: the coach, and scoring past calls against SPY
- `strategylab/`: rule-based strategies in a shadow ledger that never trades
- `sim/`: the whole system replayed over simulated days
- `backend/`, `web/`: API and the React page
- `prompts/`, `skills/`: what each role is told
