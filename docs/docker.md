# Docker

One image runs every process; compose profiles pick which.

| Profile | Containers |
| --- | --- |
| `sim` | `backend-sim`, with the fake broker inside |
| `full` | `backend`, `broker`, `guard`; moomoo OpenD runs on the host |
| `tailscale` | optional sidecar that publishes the page on your tailnet |

Pick exactly one of `sim` and `full`. CI builds the image and starts `sim`. The
`full` and `tailscale` profiles are not covered by CI; treat them as untested.

## Start the simulation

1. Copy the configuration as in the [README](../README.md#quick-start), and set
   the web password and session secret in `.env`.
2. `docker compose --profile sim up -d --build`
3. Open http://127.0.0.1:8000 when `docker compose --profile sim ps` says healthy.

On Linux the container user (uid 10001) must be able to write `config/local`,
because the settings page saves there.

## Settings for the full profile

Containers reach each other by service name, so in `config/local`:

- `backend.yaml` and `guard.yaml`: `broker_readonly_url: http://broker:8765/mcp`
  and `broker_trading_url: http://broker:8766/mcp`
- `data.yaml`: `broker_readonly_url: http://broker:8765/mcp` and
  `moomoo_host: host.docker.internal`
- `broker.yaml`: `moomoo.host: host.docker.internal` and `stop_file: data/STOP`,
  so the file survives a rebuild

OpenD listens on 127.0.0.1 by default, which containers may not reach. If you
change that, use a firewall so that other machines cannot reach port 11111.

## Everyday use

- Logs: `docker compose logs -f backend-sim`
- Restart after a settings change: the settings page names the service.
- Stop: `docker compose --profile sim down`. Do **not** add `-v`: it deletes the
  volumes with every meeting and trade.
- Backups: stop the service first, then copy its volume. The databases hold
  trading data, so keep them out of the repository.
- `env_file` passes everything in `.env` to each container.

If you change a port in `config/local`, change it in `compose.yaml` too.
