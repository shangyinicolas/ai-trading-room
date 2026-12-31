# Security

## Reporting a problem

Please use GitHub's private reporting ("Report a vulnerability" on the Security
tab) instead of a public issue, above all for anything that could place an
order, skip a risk check, or expose keys or account data. Never include real
keys or account numbers in a report.

## What the design assumes

- Whoever logs in to the page can start meetings, change risk limits and read
  the account. Reach it only on the same machine or over a private network such
  as `tailscale serve`. Never use `tailscale funnel`, port forwarding or a
  public reverse proxy.
- The broker gateway listens on 127.0.0.1. Its trading endpoint needs
  `BROKER_TRADING_TOKEN`.
- No LLM role holds an order tool. The execution step is code, and every order
  passes the hard risk checks inside the gateway's `place_order`.
- News and market data are untrusted text: prompts treat them as data, and a
  claim that cites no tool result is dropped. This lowers the risk of prompt
  injection; it does not remove it.
- Paper trading (`SIMULATE`) is the default. A real account must be named in
  `config/local/broker.yaml`; the page cannot switch to it. The software never
  asks for or stores the moomoo trade password: you unlock trading in OpenD.

## Keys and private data

Keys live in `.env` and personal settings in `config/local/`. Both are ignored
by git, and `scripts/check_secrets.py` runs before every commit and push.
