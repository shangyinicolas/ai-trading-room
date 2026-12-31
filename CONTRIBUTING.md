# Contributing

Issues and pull requests are welcome. For anything larger than a fix, open an
issue first.

## Setup

```
uv sync --group desktop
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
npm --prefix web install
```

## Checks

CI runs all of these on every pull request:

```
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest
npm --prefix web run lint
npm --prefix web run typecheck
npm --prefix web test
```

Tests never call a real LLM or a real broker. Use the fakes.

## Rules that do not bend

1. An LLM never places an order. Only the execution role, which is code, may.
2. Hard risk checks live inside the gateway's `place_order` and fail closed: a
   missing or stale input is a rejection.
3. Code and configuration decide the order of a meeting, not a model.
4. Risk limits change through configuration, never through the meeting chat.
5. Real money is opt-in, through the configuration file only. The defaults, the
   examples and the tests never use it, and nothing may turn it on by itself.

## Code style

- Money is `Decimal`, never `float`. Times always carry a time zone.
- Code, comments and commit messages are in English. Page text lives in
  `web/src/i18n.ts`.
- Comments explain why, not what.
- After changing a settings model, run
  `uv run python -m scripts.gen_config_reference`. After changing a backend model
  the page uses, run `uv run python -m backend.schema` and
  `npm --prefix web run gen:types`.
- Never commit keys, account numbers, real trades, databases, or data downloaded
  from a provider.
- Check the license of a new dependency. Copyleft licenses such as AGPL are not
  accepted.

Contributions are licensed under Apache-2.0, like the rest of the project.
