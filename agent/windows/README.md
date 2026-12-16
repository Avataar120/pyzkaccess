# zkenroll-agent (Windows)

Lets the pyzkaccess panel in Home Assistant enroll fingerprints with a ZKTeco USB reader plugged
into the PC the panel is open on: SLK20R, ZK9500, ZK6500, ZK8500R, Live20R (ZKFinger 10).
Tested: SLK20R; the templates it produces (`SR22`) are identified as is by an MA500 and an F34 Lite.

## For users

Everything starts from the panel: *person* > a free finger > **USB reader of this PC**. The panel
says what to do at each step:

1. **ZKTeco driver** (once): "ZKFinger SDK for Windows" from ZKTeco (not shipped here: ZKTeco
   software). Already there if ZKAccess is installed.
2. **Agent** (once): download `zkenroll-agent.exe` from the panel (latest GitHub release), run it,
   accept *Install*. No administrator rights: it goes to `%LOCALAPPDATA%\Programs\zkenroll-agent`,
   adds the `zkenroll://` link, a Start menu shortcut and an entry in *Settings > Apps* to remove it.
   The file is not signed: Windows SmartScreen asks once (*More info* > *Run anyway*).
3. **Pairing** (once per Home Assistant address): the panel button opens `zkenroll://pair`; the
   browser asks to open zkenroll-agent, then the agent asks in its own window whether this address
   may use the reader. Only then can the page use it.

The agent runs as an icon next to the clock, started by the page when needed; it quits after 10
minutes without use, unless *Start with Windows* is ticked in its menu.

## Security

- Listens on `127.0.0.1` only; requests whose `Host` is not `127.0.0.1:<port>` / `localhost:<port>`
  are refused (DNS rebinding).
- Any page may only learn that the agent is there and whether it is paired (`/status`). Everything
  else needs an address allowed by the user in the agent's own dialog: a page cannot pair itself.
- Templates stay in memory, are handed to the page once and wiped (2 minutes at most). Nothing is
  written to disk except the list of allowed addresses (`%APPDATA%\zkenroll-agent\settings.ini`).

## HTTP API (`127.0.0.1:47120`)

| Method | Path | Answer |
|---|---|---|
| GET | `/status` | `{agent, version, paired}`; paired pages also get `sdk: "ok"\|"missing"`, `readers`, `busy` |
| POST | `/enroll` | starts an enrollment (`409` if one is running) |
| GET | `/enroll` | `{id, state, step, steps, message, code?}`; when `done`: `template` (base64), `size`, `format` |
| POST | `/enroll/collected` | the page has the template: wiped from the agent |
| POST | `/enroll/cancel` | cancels the running enrollment |

States: `starting`, `place_finger`, `other_finger`, `lift_finger`, `done`, `collected`, `error`,
`cancelled`, `expired`. Error codes: `sdk`, `no_reader`, `reader_busy`, `timeout`, `merge`.

Links: `zkenroll://start` (start the agent), `zkenroll://pair?origin=<page address>` (pairing).

## Build

`build.cmd` uses the C# compiler shipped with Windows; nothing to install. The GitHub workflow
`agent.yml` builds it on each push and attaches `zkenroll-agent.exe` to each release.
`zkenroll-agent.exe --portable` runs it without installing (tests).
