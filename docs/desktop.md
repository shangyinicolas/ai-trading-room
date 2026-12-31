# Desktop app

The same trading room as the source version, in a window of its own. The app starts
the broker gateway, the guard and the backend, restarts one that stops, and ends
them all when you quit.

## Install

**Windows.** Run the `windows-setup.exe` file. Windows may show "Windows protected
your PC": choose **More info**, then **Run anyway**. It installs for your user only
and needs no administrator.

**macOS.** Open the `.dmg` for your kind of Mac and drag the app to Applications.
The first time, macOS refuses to open it. Go to **System Settings, Privacy &
Security**, scroll down and choose **Open Anyway**.

The warnings appear because the installers carry no paid signature. You can compare a
download with `SHA256SUMS.txt` in the release, or build the app yourself (below).

## First start

- **Demo** uses a built-in fake broker. Nothing to sign up for.
- **moomoo paper account** needs
  [moomoo OpenD](https://www.moomoo.com/download/OpenAPI) installed, running and
  logged in on the same computer.
- **Scripted** roles are free. **Real AI models** use your own API keys and cost money
  for each meeting. Look at the budgets in Settings, scheduler.

To change these later, use the plug button at the top right.

## Keep it running

Scheduled meetings and automatic stops work only while the app runs and the computer
is awake.

- On Windows, closing the window keeps the app running next to the clock. Right-click
  that icon to quit.
- On macOS, minimise the window. Closing it quits the app, after a question.

Use **one trading room per moomoo account**. Two guards on one account would each sell
shares the other one manages. The app refuses to connect to moomoo while a copy from
source runs on the same computer on the usual ports; it cannot see other computers.

## Files

| System | Folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\AI Trading Room` |
| macOS | `~/Library/Application Support/AI Trading Room` |

`demo` and `moomoo` in that folder are separate homes, each with its own
`config/local`, `.env` (your keys, as plain text) and `data`. Updating or uninstalling
the app leaves this folder alone.

A real moomoo account is experimental and is not offered on the setup page. The steps
in [On a real moomoo account](guide.md#on-a-real-moomoo-account) apply to the `moomoo`
home, with a `db_path` of its own.

## Build it

```
npm --prefix web install
npm --prefix web run build
uv sync --group desktop
uv run python -m desktop
uv run pyinstaller --noconfirm desktop/trading-room.spec
```

The second to last line runs the app from source; the last one builds it into `dist/`.
`.github/workflows/desktop.yml` makes the installers and tests each of them.
