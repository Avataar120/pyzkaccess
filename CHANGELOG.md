# Changelog

## 0.7.8 (2027-01-02)

- Library: connect to C3 panels that answer error -98 (seen on a C3-400, firmware `AC Ver 4.3.4
  Apr 15 2016`), with the `0x7B` command the official PullSDK uses
  ([#4](https://github.com/Avataar120/pyzkaccess/issues/4)). Other devices connect as before.
- Library: the connection is closed when the device refuses it; `connected` stayed true.
- Emulator: `--area-connect` emulates such a panel.
- README: what to remove from an output before posting it (commands print full card numbers).

## 0.7.7 (2026-12-29)

- Panel, *Activity*: share of fingerprints not recognised over the last 7 days, overall and per
  person, for one reader or all of them.
- Panel and dashboard card: a refused finger or card nobody is known for shows who it probably was,
  "(Alice ?)": the person let in on the same door of the same reader within the next 15 seconds.
  The person filter includes these refusals. It is a guess made for display: events,
  automations and the stored history do not carry it.

## 0.7.6 (2026-12-28)

- Panel: *Replace fingerprint* on an enrolled finger. The new fingerprint is enrolled on a reader or
  on the USB reader of the PC, with the same steps as a new finger. A reader refuses a finger it
  already knows: the current fingerprint is first taken off the reader used, and put back if the
  enrollment is cancelled, times out, fails, or Home Assistant restarts meanwhile. With the USB
  reader it keeps working until the new one is saved. On a PUSH terminal, a fingerprint that opens
  the menu (administrator) is only taken off if another credential opens it: the page says which.
- Panel: *Learn a card* is on each person of the list instead of the top of the page; the card is
  for that person, there is no longer a person to choose.

## 0.7.5 (2026-12-28)

- Panel: each fingerprint shows a badge with what it was enrolled on (the reader's name, or *USB*
  for the USB reader of a PC), also written in its details. Recorded from this version on: for a
  fingerprint enrolled before, only a USB reader is recognised (from its template), the others
  show "unknown" in the details and no badge.

## 0.7.4 (2026-12-26)

- **Administrators** (PUSH terminals, F34 Lite): an *Administrator* box per person, written with
  their UserIDs (`Privilege` 14). Not written to PullSDK devices: an MA500 has no such role, its menu
  has an admin code. An administrator already set on the terminal is kept; a role changed in the
  terminal's own menu isolates it.
- Panel, top right: every reader set up in the integration, one per line, with its status (online,
  offline, or what is running on it). The periodic check is no longer shown there: a reader
  offline was retried every 15 s and stayed displayed as "Checking". Updated as soon as a reader
  goes offline or comes back; one that did not answer when Home Assistant started is listed too.

## 0.7.3 (2026-12-25)

- PUSH terminals are no longer identified by their IP address:
  - when a terminal calls from a new address (DHCP lease, VLAN move…), its entry follows it at once, without a reload;
  - DHCP discovery recognises a terminal already set up by the serial number it calls with;
  - a new terminal is identified by its MAC address, so one offered or ignored stays the same when its address changes.
- Fingerprint settings: the 1:N threshold text had the direction reversed. The value is the minimum match score a finger must reach, so 25 is the most lenient and 50 the strictest.

## 0.7.2 (2026-12-20)

- **Auxiliary outputs** (issue #2; AUX OUT 1-4 on a C3-400, one on the MA500): one
  "Pulse aux output N" button and one "Aux output N" switch per output the device reports
  (`AuxOutCount`), and a `set_aux_output` action (`0` off, `1`-`254` pulse, `255` on until
  switched off). New option: pulse duration of the buttons (default 1 s). The device does not
  report the output state: the switch follows the last command, ends a pulse on time, and
  follows the device's own events 12 / 13 (aux output opened / closed). Verified on a
  C3-400 (4 outputs, by the reporter, with 0.7.2b1) and on the MA500 (1 output: event 12
  echoed with the output number, no event 13 at the end of a pulse).

## 0.7.1 (2026-12-16)

- **USB fingerprint readers on a PC** (ZKTeco SLK20R, ZK9500, Live20R..., ZKFinger SDK 10):
  fingerprints can be enrolled from the browser of the PC the reader is plugged into. New
  Windows tray program `zkenroll-agent` (`agent/windows`, built by CI and attached to each
  release): self-installing for the current user, `zkenroll://` link to start it, page
  pairing confirmed in a dialog, listens on 127.0.0.1 only, quits after 10 min idle (optional
  start with Windows). The enrollment dialog detects the agent and guides each step (download,
  Windows prompts, ZKTeco driver, page pairing, browser local-network permission), shown only once the USB
  reader is chosen (with the reader models to use); the reader chosen last is chosen again.
- New admin websocket command `zkaccess_native/ref/finger/import`: records a ZKFinger 10
  template (`SR22` from the SDK or `SS21` from the readers, checked) on a person's finger,
  then writes it to every V10 reader.
- Panel: the "keypad" enrollment screen showed a missing text (`keypad_note`).
- Keypad enrollment on a PullSDK reader (MA500...) starts at once, as on PUSH terminals: a
  UserID Home Assistant already wrote to the (aligned) reader needs no request to it (its
  fingers are known from the reference); a new UserID is created in the background, still
  journaled and checked, while the panel already shows the keypad steps ("Preparing the
  reader…" until the UserID can be typed).

## 0.7.0 (2026-12-13)

- **PUSH terminals** (A&C PUSH / "Security PUSH" protocol, F34 Lite and similar): the terminal
  connects to Home Assistant instead of being polled. New library modules:
  - `pyzkaccess_native.push`: `PushServer` (HTTP and TLS on one port) and `ZKPush`, a client with
    the interface of `ZKAccess` (users, rights, fingerprints, events, door control, backups);
    templates of terminals above ZKFinger 10 are translated from/to `biodata` unified templates;
    merged event codes (`SimpleEventType=1`) are mapped to the PullSDK codes (granted finger 14,
    unknown finger 34...);
  - `pyzkaccess_native.web`: the terminal's web page (identity, device type, server address)
    and a search of terminal web pages on a network;
  - `pyzkaccess_native.push_emulator`: a simulated PUSH terminal for tests.
- Integration: the search also lists PUSH terminals (by their web page); the wizard logs in to
  the web page (login kept in the entry for the settings menu, redacted from diagnostics), switches the terminal to A&C PUSH after a warning (it
  erases the terminal), writes Home Assistant's address as its server and waits for its first
  contact. One PUSH server per port (default 8088, TLS with a self-signed certificate) is
  shared by all PUSH terminals. A DHCP-discovered ZKTeco device without TCP 4370 is offered as
  a PUSH terminal. A PUSH terminal is never rebooted for "slowness" (its polling interval is not
  a response time), and its tables are re-read as soon as it reports a change.
- **Physical finger** (`renumber_template`): when a physical finger is assigned to a template
  from the panel, the template's `FingerID` is rewritten on the device to the physical finger
  number (0 = left little finger … 9 = right little finger), swapping with whatever template
  already held that number. Works on PullSDK readers and PUSH terminals.
- **Home Assistant is the source of truth** (0.7.0): one list of persons, cards, keypad codes
  and fingerprints is kept by Home Assistant (private store `.storage/zkaccess_native.reference`,
  templates included) and written to every reader. It is built once, at the update, from the
  first PullSDK reader (nothing is rewritten on a reader that already holds it).
  - Each reader is compared with what was last written there and only the difference is
    written. A change made behind Home Assistant isolates the reader (nothing more is written
    to it) until it is aligned from the *Devices* tab; credentials added on a reader without a
    request (card, code, finger enrolled at the keypad) are taken off it and listed in the new
    **To assign** tab, with their template, to be given to a person or deleted.
  - A fingerprint goes to every reader of its algorithm (ZKFinger 10 / 13); a finger enrolled in
    both formats is one entry. The panel shows, for every person, card, code and finger, whether
    each reader holds it, and alerts when a finger is missing in a reader's format.
  - Fingers are numbered by physical finger on every reader (0 = left little finger …
    9 = right little finger).
  - Settings are split: installation-wide (categories, numbering, notifications, panel title)
    and per reader (door, backups, maintenance). The 0.6 per-reader synchronisation option and
    the "copy people from another reader" step are removed.
  - The panel says at the top right what runs on the readers (synchronisation, check,
    enrollment, identification). Enrollment and identification ask which reader to use.
- **Fingerprint enrollment on PUSH terminals** (F34 Lite...): the panel gives the terminal's own
  steps (*Menu > User Mgt. > New User*, UserID **1**, *Fingerprint*) at once, without asking the
  terminal anything. The terminal uploads the new template by itself about a second after the
  enrollment, even while its menu is open (it then refuses queries): Home Assistant takes it from
  that upload, writes it to the other readers at once and to the terminal under the person's
  UserID, then deletes UserID 1. Refused when UserID 1 belongs to a person (plain numbering).
- Library, PUSH: `ZKPush.take_uploaded_templates()` (templates uploaded by the terminal),
  `ZKPush.batch()` (writes sent in one poll instead of one poll each), `save_user`/`save_template`
  write without reading first, a terminal that never sends its rights back is not asked again,
  and detaching a terminal wakes the commands waiting for it.
- PUSH repair issue "does not call Home Assistant": fixable (*Submit* rewrites the server
  address) only when the web login is kept; otherwise it explains how to use *Reconfigure*.
- Diagnostics: the web login of a PUSH terminal is hidden.
- Web page emulator: a restart waits for its port to be free again (tests on macOS).

## 0.6.7 - 2026-11-29

- **Panels with several doors** (C3-200/400, #1): the *Door* tab of the panel only showed door 1.
  It now has a door selector (Door 1 … Door N, from the device's `LockCount`): state, remote
  opening and door settings apply to the selected door. A door the device does not have is
  refused (WebSocket API and `open_door` action) with a clear message.
- **Linkage events** (code 6, C3 panels): their card field holds the linkage ID, not a card
  number; the integration no longer records it as a card.
- README: the C3-400 is now listed as reported working (#1).

## 0.6.6 - 2026-11-29

- **Logs no longer expose card numbers or passwords** (#1): a debug log attached to an issue
  showed the card numbers of every user (decoded `user` rows and raw frames) and the device
  communication password (connect frame). At every log level:
  - card numbers (`CardNo`, `Cardno`, real-time log) keep only their last 4 digits (`****3260`);
  - passwords, `ComPwd` and similar parameters are replaced by `***`;
  - the raw `<<` / `>>` frames keep their header, session bytes and CRC, but the data of
    connect requests, table reads/writes/deletes, buffered answers and real-time log answers
    is replaced by its length (the decoded content is logged, masked, on its own lines);
  - a table that cannot be decoded logs its header (field list) instead of its first 128 bytes.
  New module `pyzkaccess_native.redact` with the helpers.

## 0.6.5 - 2026-11-28

- **C3 panels** (#1, second report): their tables declare the UserID as a string (`Pin=s3` in
  `user`, `userauthorize`, `templatev10`...) where the MA500 uses an integer. The library now
  decodes a decimal text `Pin` as an `int`, so both kinds of devices give the same rows and the
  Home Assistant integration no longer fails with `unsupported operand type(s) for -: 'str'
  and 'int'`. A text UserID that is not a plain number (`"007"`, `"A12"`) stays a string; the
  integration ignores it and says so once in the log.
- Emulator: `C3_TABLE_CONFIG` and `--c3` (text UserIDs + 36-byte real-time log), as reported
  by a C3-400.

## 0.6.4 - 2026-11-28

- **C3 panels (C3-100/200/400) with a recent firmware** (#1): their real-time log sends 36-byte
  records (UserID as a 24-byte text) instead of 16. `poll()` / `parse_rtlog()` now detect the
  format, remember it per device (`detected_rtlog_format`) and accept `rtlog_format=16|36` to
  force it. The error for an unknown format now shows the payload.
- Logs: at DEBUG level, each new real-time log answer (split into records), the table layout
  and every table read with its decoded rows. Fingerprint templates are logged as size + hash
  only, passwords are masked.
- Home Assistant integration: new option *Real-time log format* (Auto / 16 bytes / 36 bytes);
  the detected format is remembered across restarts and shown in the options and diagnostics,
  along with the device name.
- Emulator: `--rtlog-format 36` (and `DeviceState(rtlog_format=36)`) to emulate a C3 panel.
- README: how to collect debug logs and diagnostics from Home Assistant for an issue.

## 0.6.3 - 2026-11-24

- Home Assistant integration: **two cards per category** (category numbering). The device
  keeps one card number per UserID, so card 2 is stored on UserID 9000 + the category's UserID
  (9120 for 120), with the same name and access rights. It follows the person and category
  switches, renaming and deletion; its events carry the person and category of card 1. The
  panel shows Card 1 / Card 2 per category, and "Learn a card" lets you choose the slot (first
  free one by default). Not available for person 99 (9990-9999 are the identification's
  temporary UserIDs).
- Home Assistant integration, finger identification: the panel no longer redraws the hands
  while the fingerprints are isolated on the temporary UserIDs (they showed as empty); the view
  is re-read once everything is back in place. A finger of another person is refused at the
  first reading, without isolating its fingerprints and asking for it again.

## 0.6.2 - 2026-11-24

- Home Assistant integration, security: card numbers are no longer in the
  `zkaccess_native_access` event, in the attributes of the event entity (recorder history) nor
  in the activity sent to users who are not administrators; a new `card_known` field tells
  automations whether the card is known. The logbook says "Unknown card" instead of its number.
- Home Assistant integration, security: the raw actions `set_user`, `delete_user`, `grant`,
  `revoke` and `list_users` are reserved to administrators.
- Home Assistant integration: the check for a pending fingerprint journal no longer touches the
  disk on the event loop at every poll (state kept in memory, read once at setup).
- README: installation from the HACS search first.

## 0.6.1 - 2026-11-23

- Home Assistant integration, panel and activity card: dates and times follow the user's Home
  Assistant profile (12 h / 24 h, and the server or browser time zone), as in the rest of HA.
- Home Assistant integration, settings: the *Used by* column of the categories lists every
  person (it stopped at the first four, without saying so).
- Home Assistant integration, finger identification: a finger of another person than the one
  being edited is refused (the panel says whose finger it is, and which one) and nothing is
  changed; the panel shows the current finger on the hand and the category; the finger is no
  longer placed at once, *Confirm* records it, by default on the current finger (or the one
  chosen to start). The category can be changed from the same dialog (the fingerprint
  moves to the UserID of that category).
- Home Assistant integration: journaled fingerprint operations. Identification, moving a
  fingerprint to another category, deleting one, assigning an unassigned UserID, renaming,
  card/code, enrollment preparation and slot repair write the state of the UserIDs they touch
  (templates with their data) to a journal on disk first, then check the device byte for byte
  (finger slots, data, own and unshared internal slot). Any difference or error writes these
  UserIDs back as they were; an interrupted operation (restart, frozen device) is settled at
  the next poll and retried every minute, with a notification. The end of an identification
  is checked against the journal, and falls back to it when the temporary copies are lost.
- Home Assistant integration: notification when fingerprints or UserIDs disappear from the
  device without an operation of Home Assistant.
- Home Assistant integration: response time history in the panel (Settings): chart of the
  hourly measurements read from the recorder (24 h, 7 days, 30 days, 1 year; hourly or daily
  average with min-max band beyond 7 days), with the reboot threshold and the reader reboots,
  which are now kept for a year.

## 0.6.0 - 2026-11-22

- Home Assistant integration: the store is saved safely from device operations, which run
  outside the event loop (Home Assistant's delayed save was scheduled from that thread, and the
  file was written from data an operation could still be changing).
- Home Assistant integration: during the 25 s a device takes to reboot, an action started by the
  user (panel, action, button, switch) stops at once with "the reader is rebooting, try again in
  N s"; internal operations (schedules, identification) wait for the end of the boot.
- Home Assistant integration: **Repairs** issues, removed by themselves: device unreachable for
  more than 30 minutes; device rebooted for slowness at least twice in 24 hours.
- Home Assistant integration: icons in `icons.json` (entities and actions), `PARALLEL_UPDATES`
  declared, diagnostics include the maintenance settings, last response time and reboot.
- **Fix (MA500): finger identification reported "not the same finger".** The MA500 takes about
  20 to 45 s to match a template copied to a new UserID (measured). A reading that does not
  conclude (unknown finger, the former owner, another UserID seen once) now asks for the finger
  again instead of reporting another finger, and the second step waits up to 90 s. The restore also checks that the templates are bound to
  the user's slot, and rebinds them otherwise.
- **Fix (MA500): fingerprints recognized as another person.** Rewriting a user's record
  (rename, card, code) without its internal slot made the MA500 move the user to the lowest
  free slot while its fingerprint templates stayed bound to the old one: they failed, or matched
  the next user given that slot. The library now rewrites a user with its own slot, checks it,
  and rebinds the templates if the device moved it anyway (`rebind_templates`,
  `check_template_slots`, `repair_template_slots`). The emulator now behaves like the MA500.
- Home Assistant integration: safety net, every read of the device checks that each template is
  bound to its own user's slot, and rebinds it otherwise (with a notification).
- Home Assistant integration: each reading during a finger identification is logged (step,
  UserID reported, event code).
- Code: the coordinator is split into `identify.py`, `phones.py`, `maintenance.py` and
  `helpers.py` (no behaviour change).

## 0.5.3 - 2026-11-22

- Home Assistant integration: the automatic reboot of a slow device could not happen during
  the first 6 hours after the host started (cool-down measured from the host's boot).

## 0.5.2 - 2026-11-22

- Home Assistant integration: faster finger identification on a UserID with several
  fingerprints. Fewer exchanges with the device (4 fingerprints: 11 instead of 18 to separate
  them, 14 instead of 26 to put them back), and the result shows as soon as the finger is
  recognized while the fingerprints are put back in the background (an action started
  meanwhile, such as deleting that fingerprint, waits for it).
- Home Assistant integration: **maintenance**. Reboot button and `restart` action; nightly
  reboot at 04:00 after the clock sync and backup; hourly response-time measure (diagnostic
  sensor) with a reboot when it is over 0.5 s (at most every 6 h). Both options can be turned
  off in Settings, where the response time can also be measured on demand. No reconnection
  attempt while the device boots.
- Protocol: reboot (control operation 3) verified on the MA500.
- Panel Settings: changes are saved at once (no Save button); the General / Maintenance card
  is at the top of the right column.
- Panel and activity card: their URL carries a hash of the file, so an update is always
  loaded (it could stay cached when the version number did not change).

## 0.5.1 - 2026-11-22

- README: supported devices made explicit (PullSDK / ZKAccess access control devices; time
  attendance terminals such as MA300, F22, SpeedFace use another protocol), with a quick check.
- README: security advice, do not wire the door lock to the relay of a reader mounted
  outside (tearing it off would expose the wires); keep the lock relay indoors and let Home
  Assistant open the door.

## 0.5.0 - 2026-11-22

- Home Assistant integration: **Reconfigure** a device (new address, port or password)
  without losing anything; a refused communication password asks for the new one (reauth).
- Home Assistant integration: ZKTeco devices (MAC prefix 00:17:61) found by DHCP are offered
  for setup, and a configured device's new address is picked up.
- Home Assistant integration: **device triggers** for the automation editor: category
  presented (optionally by one person), access denied, unknown card, unknown fingerprint.
- Home Assistant integration: one **switch per person** (access enabled), and the actions
  `set_access` (person or one of their categories) and `rename_person`. The raw UserID
  actions are marked advanced.
- Home Assistant integration: the activity card works for any logged-in user (reading the
  history no longer needs an administrator).
- Home Assistant integration: door sensor and door alarm disabled by default when no door
  contact is wired; buttons use the same connection path as everything else; errors are
  translated (English, French).
- Panel: "Device relay" renamed "Reader opens its lock", with an explanation.
- Home Assistant integration: a refusal for lack of rights (event 23, a category without the
  device lock) gives the real method (fingerprint, card or code, deduced from the UserID's
  credentials) instead of "other": the MA500 sends no verify mode for it.
- Blueprints: run actions for a category, open and disarm, lock and arm when leaving, alert
  on repeated refusals (`blueprints/automation/zkaccess_native`).
- Emulator: `DeviceState.door_sensors` sets the door contacts of the status record.
- README: manual installation without HACS (download a release, copy
  `custom_components/zkaccess_native`, restart).

## 0.4.2 - 2026-11-22

- Panel: no browser error when its script is loaded again (e.g. after renaming it).
- Home Assistant integration: dashboard card `custom:zkaccess-activity-card`, loaded
  automatically: the access activity with the same rows as the panel's Activity tab (person,
  category, fingerprint / card / phone, second presentation, refusals), live; options
  `title`, `limit`, `filter` (all / open / actions / denied), `person`, `device`.
- Home Assistant integration: logbook entries in French when Home Assistant is in French
  (method, second presentation, refusals).

## 0.4.1 - 2026-11-22

- Home Assistant integration: the sidebar name of the *Access control* page can be changed
  in its Settings (empty = default); applied at once, kept across restarts.

## 0.4.0 - 2026-11-22

- New logo (integration brand icons regenerated from `docs/assets/logo.svg`).
- Home Assistant integration: the access event no longer uses the deprecated
  `DeviceRegistry.async_get_device` (removed in Home Assistant 2027.8).
- Home Assistant integration: no more "Unable to remove unknown job listener" error
  when the entry is reloaded (listeners were removed twice on shutdown).
- Library: removing or moving a single fingerprint no longer relies on a delete with two
  conditions (`Pin` + `FingerID`). The MA500 (firmware 6.64) acknowledges such a delete
  but removes nothing, so moved fingers stayed on the source UserID. A single finger is
  now removed by deleting the user's templates (`Pin` only) and writing the others back.
- Library: new `move_templates()` moves all the fingers of a UserID in one go (copies
  first, then one delete); new `lock` property to run several calls as one sequence.
- Emulator: like the MA500, ignores deletes with several conditions
  (`DeviceState(multi_condition_delete=True)` restores the old behaviour).
- Home Assistant integration: when the device stops answering, reconnection attempts
  back off (5 s, doubling up to 60 s) instead of retrying on every poll; panel actions
  still try at once. A panel operation now runs as one sequence, without polls in between.
- Home Assistant integration: merging a UserID into a category moves its fingers in one
  go and keeps their physical finger.

- Home Assistant integration: **identify a finger** on the reader from the panel (on a
  person, or from a free finger). The page shows the person, UserID and fingerprint slot,
  places it on the hand and offers to delete it; meanwhile the reader's events run no
  automation. A UserID with several fingerprints is separated for a moment on temporary
  UserIDs (9990-9999) without rights, then restored and checked (also after a restart).
- Home Assistant integration: the reader polling interval can be set in the panel's
  Settings (0.3 to 3 s; also in the integration options) and applies without a reload.
- Backups no longer fail with "truncated record in table 'template'": the legacy
  `template` table is left out when `templatev10` exists (the MA500 fills it by itself with
  pre-v10 templates keyed by internal slot, a firmware cache), at backup and at restore.
- Home Assistant integration: a phone access that releases the door no longer adds a
  second "Remote opening" line (the device's echo of that command is ignored), and events
  of the temporary UserIDs of an identification never reach the history.
- Panel: fingers are aligned whether enrolled or not, and a vertical line separates the
  two hands on wide screens.
- Home Assistant integration: each category can be switched off for one person (*Active*
  column of the person's categories). The device refuses its fingers, card and code, and
  the integration reports them as denied, phones included; a second presentation or a
  toggle that leads to a switched-off category is denied too. Kept when the whole person
  is disabled and enabled again.
- Panel: *Learn a card* wrote card 0 (refused: "not a valid value at 'card'") when the
  number field was empty; the card presented on the reader is used then, and a missing
  number gives a clear message.
- Second presentation: the gap is measured with the device's time of each event, not when
  Home Assistant receives it (polling no longer adds to it), and the default delay is
  5 s instead of 3 s (`RepeatDetector(window=5.0)`; `check(key, when=...)` takes a timestamp).
- Library: `scan(networks)` finds devices on any subnet by trying TCP port 4370 on each
  address of the ranges (in parallel, at most /22 each) and reading their identity;
  CLI `zkaccess scan 192.168.5.0/24`. UDP `discover()` only reaches the same subnet.
- Home Assistant integration: adding a device starts with a search (UDP broadcast, plus a
  TCP scan of Home Assistant's subnet and of the ranges you type), then the device is
  picked from a list or entered by hand. The ranges of the devices already set up are searched
  too, and those devices are listed as such; when nothing is found the search form comes
  back, and submitting it again goes to the manual entry. A blank
  device name no longer gives a blank entry title.
- Panel: no more confirmation when a category's *Device relay* is unchecked (it only
  changes the device's own output; automations receive `action` instead of `granted`).
- README and `examples/home_assistant_automations.yaml`: automations for fingerprints,
  cards and phones (relay driven by Home Assistant, alarm, garage, rules by method, per
  person, double badge, repeated refusals, reader offline). `granted` and `action` only
  differ by the device relay: react to both.

## 0.3.0 - 2026-11-22

### Home Assistant integration
- **Phones as credentials**: Home Assistant NFC tags declared as readers, phone pairing from a
  person's page, per-phone category and on/off; scans produce the usual access event
  (`method: phone`), with second presentation and toggle; the door relay is released when the
  category drives it.
- **Toggle** category type: the category is chosen from the state of an entity.
- `binary_sensor.<device>_connected` (connectivity) and `sensor.<device>_clock_offset`.
- Diagnostics download with personal data redacted.
- Access event: new `toggle` and `phone` fields.
- Panel: confirmation before a category change removes the right to open from existing
  UserIDs; instant updates for integration-side changes (finger on the hand, phones);
  busy indicator; a finger can be un-placed from the hand; device clock and device info moved
  to Settings; "Reload from the device" button; NFC tags labelled explicitly; door choice
  only shown on multi-door devices.

## 0.2.1 - 2026-11-22

- Enrollment wizard: the keypad menu is `3` (backup fingerprint), not `1` (add user). The
  page creates the UserID first and menu `1` refuses an existing UserID (verified on the
  MA500, as well as several fingers per UserID with menu `3`).
- Docs: keypad enrollment, event 23 for a known credential without access rights, events
  27 / 34 for unknown cards and fingerprints, slow filtered reads of the `transaction` table.

## 0.2.0 - 2026-11

### Home Assistant integration
- **Access control** page in the sidebar (administrators only), English and French:
  people, two-hand fingerprint view, enrollment wizard, card learning, cards and keypad
  codes per category, unassigned UserIDs, activity log, door relay and settings, action
  categories, backups.
- People and **action categories**: UserID = person number + category digit; per-category
  relay rights; refused credentials of no-relay categories reported as `action`.
- **Second presentation** (double badge) per category.
- Enable / disable a person with remembered rights; link to a Home Assistant person.
- Richer access event (`result`, `person`, `person_name`, `category`, `method`,
  `gesture`...), logbook entries, activity history, new counters and "last person" sensor.
- Automatic backups (on change and nightly, with retention), restore, import, download.
- Notification when a user is added on the device keypad; nightly clock sync.
- Breaking: action and event fields use `user_id` instead of `pin`; `last_user` sensor
  replaced by `last_person`; `users`/`templates` counters replaced by `people`,
  `fingerprints` and `cards`.

### Library
- Vocabulary: **UserID** (`user_id`) instead of PIN, **slot** instead of UID. The old names
  still work with a deprecation warning.
- `CategoryScheme` (person + category numbering), `RepeatDetector` (double badge).
- `DoorSettings`, `get_door_settings()` / `set_door_settings()`.
- `move_template()`, `get_templates(with_data=False)`, `revoke()` returns the removed rights,
  `restore_authorizations()`.
- Python 3.10+.

## 0.2.0 - 2026-11

### Library
- Vocabulary: users are identified by their **UserID** (`user_id`, device field `Pin`); the internal
  slot that binds templates is `slot` (device field `UID`). `pin` and `uid` still work but are
  deprecated.
- `CategoryScheme`: "person + category" numbering of UserIDs.
- `RepeatDetector`: detects a credential presented twice within a delay (double badge).
- `get_door_settings` / `set_door_settings` (`DoorSettings`).
- `move_template`, `get_templates(with_data=False)` (fast, no biometric data),
  `revoke` now returns the removed rights and `restore_authorizations` puts them back.

### Home Assistant integration
- **Access control page** in the sidebar (administrators only): people, hand view of the
  fingers, enrollment wizard, card learning, one card and one code per category, unassigned
  UserIDs, live activity log, door relay and settings, action categories, backups.
- People and action categories, with per-category device relay and second presentation.
- Access events enriched with person, category, method and gesture; new `action` result;
  logbook entries.
- Automatic backups on every change and nightly; restore by merge or exact copy.
- Notification when a user is added on the device keypad.
- Breaking: services take `user_id` (was `pin`) and `code` (was `password`); event attributes
  `pin` became `user_id`; sensors are `people`, `fingerprints`, `cards` and `last_person`.
- English and French.

## 0.1.1 - 2026-11-22

- Home Assistant integration logo (shipped in `brand/`, shown from Home Assistant 2026.3).
- Logo in the README.
- No functional change in the library.

## 0.1.0 - 2026-11

First public release.

- Pure-Python PullSDK / ZKAccess client: session, parameters, clock, tables
  (read with buffered transfers, write, delete, count), real-time log, control commands.
- Typed helpers for users, fingerprint templates and door authorizations, with safety
  checks (record merge, UID collision, no accidental table wipe, cascade delete).
- JSON backup / restore, byte-exact for fingerprint templates.
- `zkaccess` command line tool.
- Device emulator for tests.
- Home Assistant integration (HACS): access event entity, bus events, door sensors,
  counters, open-door buttons, user management services.
