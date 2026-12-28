# ZKTeco "Access Control PUSH" (ADMS) HTTP protocol

This document describes the HTTP protocol that ZKTeco access-control terminals speak
when they are set to **A&C PUSH** (also called "Security PUSH" or ADMS). It is the
protocol used by ZKBio CVAccess / ZKBioSecurity. It is **not supported yet** by
`pyzkaccess_native`: this page is groundwork for a future push transport, written next
to [PROTOCOL.md](PROTOCOL.md) (PullSDK / C3) so the two can be compared.

Sources: ZKTeco's *Security PUSH Communication Protocol* (PUSH protocol 3.1.2, document
dated January 2021) and the F34 Lite user manual (2025-12). Those documents are
copyrighted by ZKTeco and are not redistributed here; this page restates the technical
facts in our own words.

Status markers:

- **[documented]**: stated in the vendor documentation, not yet checked on a device;
- **[verified]**: seen on a real device;
- **[assumed]**: deduced, not tested yet. Reports are welcome.

Reference hardware: ZKTeco **F34 Lite**, firmware `ZMM501-NF24HC-Ver2.1.15`,
`PushVersion=Ver 3.1.2S-20250616`, set to A&C PUSH. Items seen on it are marked
**[verified]**; everything else is **[documented]**.

---

## 1. Overview

- The **device is the HTTP client**, the integration is the **server**. Every exchange
  is started by the device: it uploads data as soon as it has some, and it polls the
  server for pending commands.
- HTTP/1.1 over TCP, **inside TLS by default on the F34 Lite**: even with a plain IP
  address as server, the terminal opens a TLS connection (TLS 1.3 negotiated) because
  the *HTTPS* option of *COMM. > PC Connection* is on out of the box. It **accepts a
  self-signed certificate without checking it** **[verified]**. A server that peeks at
  the first byte (`0x16` = TLS handshake) can serve both TLS and plain HTTP on one port
  **[verified]**.
- The server address and port are typed on the device (menu *COMM. > Cloud Server
  Settings*, IP address or `http://` domain + port).
- The terminal keeps a persistent connection (`Connection: Keep-alive`) and reconnects
  `ErrorDelay` seconds after the server disappears **[verified]**.
- Bodies are ASCII text. Records are lines separated by `LF`; fields inside a record are
  `key=value` pairs separated by `TAB`. User names are UTF-8 (GB2312 when the device
  language is Chinese).
- Every request carries `SN=<serial number>` in the query string.
- Typical headers sent by the device: `User-Agent: iClock Proxy/1.09`,
  `Accept: application/push`, `Content-Type: application/push;charset=UTF-8`.
- The server should answer `200 OK` with a `Date:` header in GMT: the device uses it to
  set its clock.

### Switching a terminal to A&C PUSH (F34 Lite)

- Out of the box the F34 Lite speaks ZKTeco's cloud protocol "BEST" (ZKBio Zlink).
  *System > Device Type Settings* on the keypad, or *Device Type Settings* on the
  terminal's web page (manual §18.8.3), switches it to **A&C PUSH** (access control) or
  **T&A PUSH** (time attendance, no door logic). Use **A&C PUSH**.
- The whole first set-up can therefore be done from a browser: find the terminal's IP,
  switch the device type, wait for the restart, then set the server address (below).
  It always takes two steps: the server address menu only exists in PUSH mode, and the
  switch restarts the terminal.
- **Changing the device type wipes all data on the terminal** and restarts it.
- Set the fingerprint algorithm (§7) at the same time, before enrolling anyone.

### Pointing the terminal at the server (first set-up)

- On the terminal: *M/OK > COMM. > Cloud Server Settings* (user manual §8.5). The menu
  only exists once the device type is PUSH.
- Or on the terminal's web page (`https://<terminal IP>`, *Cloud Service Setup*,
  manual §18.6.3; default account `admin` / `admin@123`, to be changed).
- Fields: *Enable Domain Name* (off: IP address; on: `http://` host name), *Server
  Address*, *Server Port*, optional proxy. The vendor's own on-premise set-up (ZKBio
  CVAccess, manual §21.1) uses a **local IP address and port**: "cloud" is only the menu
  name. For a home server, give a LAN IP address (reserve it in DHCP), not a domain name.
  The F34 Lite still uses TLS in that case when its *HTTPS* option is on (default, §1).
- An icon appears in the top-right corner of the standby screen once the server answers.
- The device only polls a server it already knows, but the first set-up can be
  **scripted through the terminal's web page** **[verified]** (see "Web page" below).
  Afterwards the address can also be changed with `SET OPTIONS` (§6.5).

### Web page (HTTPS, port 443) **[verified]**

Undocumented; observed on firmware 2.1.15. Plain HTML forms, a session cookie and a
per-page `hash` field (read it from the page, send it back):

| Action | Request | Fields |
|---|---|---|
| Log in | `POST /action/login` → `302` to `start.html` (success) or `login.html` (failure) | `username`, `password` |
| Server address | `POST /action/deviceset?act=3` (page `cloud.html`) | `cloudserver`, `cloudport`, `proxyserverip`, `proxyserverport`, `hash`; the checkboxes `WebServerURLModel` (domain mode) and `proxysetting` are only sent when ticked |
| Fingerprint algorithm | `POST /action/PCSysset?act=2` (page `pc_fingerset.html`) | `ZKFPVersion` (`10` / `13`) plus the other fields of the page (`VThreshold`, `MThreshold`, `FingerSensitivity`, `FPRetry`, `FpSelect`), `hash` |
| Door settings | `POST /action/PCSysset?act=4` (page `pc_doormngset.html`) | the whole form must be sent back. In A&C PUSH (`AccessRuleType=1`) the active door-sensor field is `TYPE` (`0` none, `1` NO, `2` NC, default `2`); `DSM` belongs to the other layout. Other fields: `DRIVERTIME` (lock time), `DECTORTIME` (sensor delay), `Door1VerifyType`, `Door1ValidTZ`, `Door1KeepOpenTimeZone`, `AuxInOption`, `Readvstype` (RS485 reader mode), `host` / `slave` (in / out) … |
| Device type | `POST /action/PCSysset?act=7` (page `pc_devicetype.html`) | `protocol` (`1` PUSH, `2` BEST), `device` (`0` T&A PUSH, `1` A&C PUSH, only sent with `protocol=1`), `hash`. **Wipes all data and restarts the terminal** (the page warns before submitting). Read only so far: not submitted on the reference terminal |
| Device information | `GET deviceinfo.html` (logged in) | device name (`F34 Lite`), serial number, MAC address, fingerprint algorithm (`ZKFinger VX13.0`), platform (`ZMM501_TFT`), manufacturer, production date, as plain text |
| Communication settings | `POST /action/deviceset?act=18` (page `connectset.html`) | terminal ID (1-254), `comkey` (6-digit communication password), `IsSupportSSL` checkbox (the *HTTPS* option: TLS towards the server), `hash` |
| Network | `POST /action/deviceset?act=1` (page `common.html`) | `netdhcp` (checkbox: sent, value `0`, only when DHCP is wanted), `dhcphidden`, `ipaddress`, `subnet`, `geteway` (sic), `DNS`, `hash`. Read only so far |
| Date and time | `POST /action/deviceset?act=4` / `act=5` (page `datetime.html`) | manual date/time (`datevalue`, `timevalue`…) and daylight saving (`dstfunon`, `dlstmode`, start/end fields). Read only so far |
| Fingerprint settings | page `pc_fingerset.html` (same form as *Fingerprint algorithm*) | choices: `VThreshold` 10-35 (1:1), `MThreshold` 25-50 (1:N) — **[verified] on the F34 Lite (VX10.0) a *lower* value is more tolerant** (more fingers recognised; the usual ZKTeco meaning). The web form only offers 25-50; whether the terminal honours a value below 25 pushed directly is under test, `FingerSensitivity` 0 low / 1 medium / 2 high, `FPRetry` 1-9, `ZKFPVersion` 10 / 13, `FpSelect` (fingerprint image: 0 when enrolling, 1 when matching, 2 always, 3 never) |
| Forgotten password | `POST /action/lostpassword?act=12` | `pin`, `password` of a **super administrator** stored in the terminal; resets the web password to `admin@123` |

- The `hash` field is the same on every page of one session.
- The session cookie (`-webcomm-session-`) has the `Secure` flag: use HTTPS, over HTTP
  the login "succeeds" but no page opens afterwards. Pages are plain URLs (the menu loads
  them in a frame): `GET /<page>.html` with the cookie; without it, `302` to `login.html`.
- Answers are small HTML pages with `alert('…')` in the device language (here Spanish,
  e.g. `Cambio correcto!`).
- **Two failed logins lock the web page for 2 minutes**; logging in again while an old
  session is open can also trigger the lock.
- **Password traps** **[verified]**:
  - change form: `POST /action/changepwd` with `oldpassword`, `adminpwd`, `readminpwd`,
    `hash`; answer `Cambio correcto!` (saved) or `Cambio fallido!` (refused, no reason
    given). Stated rule: at least 8 characters with upper case, lower case, digits and
    special characters;
  - the change form fields are limited to **15 characters** (`maxLength=15`) while the
    login field allows 16: a longer password typed in a browser is silently cut to 15
    when saved, and the login then fails;
  - a 15-character password containing `-` was refused, the same password with `@` and
    14 characters was accepted: use `@` (as in the factory password) and **14 characters
    or fewer**;
  - the factory password `admin@123` cannot be set again through this form (no upper
    case).
  - Recovery: a **super administrator** (at the keypad: *User Mgt.* → user → *User Role*
    → *Super Admin*; a user created at the keypad is uploaded with `privilege=0` first,
    then again with `privilege=14` once promoted), then the forgotten-password form.
- Factory account `admin` / `admin@123`; the first login did not force a password
  change.
- **Changing the fingerprint algorithm wipes users, templates and logs and restarts
  the terminal** (warning shown by the page), but keeps the network and server
  settings: the terminal reconnected to the server by itself about 20 s later.
- In PUSH mode, *COMM. > PC Connection* can also open the standalone TCP port 4370
  (*System > Security > Standalone Communication*, protected by a Comm Key). That port
  speaks ZKTeco's standalone SDK protocol, not the C3 protocol described in
  PROTOCOL.md.

## 2. Endpoints

| Method + path | Direction | Purpose |
|---|---|---|
| `GET /iclock/cdata?SN=…&options=all&pushver=…` | device → server | First contact (§3.1) |
| `POST /iclock/exchange?SN=…&type=publickey\|factors` | device → server | Key exchange, encrypted mode only (§3.4) |
| `POST /iclock/registry?SN=…` | device → server | Registration (§3.2) |
| `POST /iclock/push?SN=…` | device → server | Download server configuration (§3.3) |
| `POST /iclock/cdata?SN=…&table=options` | device → server | Upload device parameters |
| `GET /iclock/getrequest?SN=…` | device → server | Poll pending commands (§5) |
| `POST /iclock/devicecmd?SN=…` | device → server | Return command results (§5) |
| `POST /iclock/cdata?SN=…&table=rtlog` | device → server | Real-time event (§4.1) |
| `POST /iclock/cdata?SN=…&table=rtstate` | device → server | Door / relay / alarm status (§4.2) |
| `POST /iclock/cdata?SN=…&table=tabledata&tablename=…&count=…` | device → server | Data created on the device: users, templates… (§4.3) |
| `POST /iclock/querydata?SN=…&type=tabledata\|count&cmdid=…&tablename=…` | device → server | Answer to a `DATA QUERY` / `DATA COUNT` / `ACCOUNT` command (§6.3) |
| `GET /iclock/ping?SN=…` | device → server | Keep-alive during large uploads |

All requests after registration carry `Cookie: token=<token>` (§3.5).

## 3. Session set-up

### 3.1 First contact

```
GET /iclock/cdata?SN=<SN>&options=all&pushver=<device push version>
```

- Device **not registered** on the server: answer `OK`. The device then registers (§3.2).
- Device **registered**: answer the configuration block (same keys as §3.3) preceded by
  `registry=ok` and `RegistryCode=<code>`.

The doc says the device registers again on every connection. Observed first request
**[verified]**: `GET /iclock/cdata?SN=…&options=all&pushver=3.1.2&DeviceType=acc&PushOptionsFlag=1`;
after a restart the F34 Lite registered again (`/iclock/registry`) even though the
server knew it. Then: `POST /iclock/push`, `GET /iclock/ping`, `POST
/iclock/cdata?table=options` (device parameters: counts of users / fingerprints /
records, `FPVersion`, firmware, platform), then `getrequest` polling and the pending
`rtlog` / `rtstate` records.

### 3.2 Registration

```
POST /iclock/registry?SN=<SN>
DeviceType=acc,~DeviceName=…,FirmVer=…,PushVersion=…,MAC=…,LockCount=…,ReaderCount=…,…
```

The body is **one comma-separated** list of device capabilities. Useful keys:

| Key | Meaning |
|---|---|
| `DeviceType` | `acc` (access control) or `att` (attendance) |
| `~DeviceName`, `FirmVer`, `PushVersion`, `MAC`, `IPAddress` | identification |
| `LockCount`, `ReaderCount`, `AuxInCount`, `AuxOutCount` | number of doors and I/O |
| `MachineType` | model family (`101` in the vendor example) |
| `~MaxUserCount`, `~MaxAttLogCount`, `~MaxUserFingerCount` | capacities |
| `~ZKFPVersion` | fingerprint algorithm major version (see §7) |
| `VerifyStyles` | bit field of supported verification modes (Appendix: §8.2) |
| `EventTypes` | 32-byte hex bit field of supported event codes |
| `DateFmtFunOn` | `1`: user validity dates use the packed ZK date format, `0`: `YYYYMMDD` |
| `MultiBioDataSupport`, `MultiBioVersion` | "unified template" support per biometric type (§7) |
| `AccSupportFunList` | long bit string of optional features |

Answer: `RegistryCode=<random string, up to 32 bytes>`. HTTP `406` refuses the device.
The server is free to accept only known serial numbers.

Values sent by the F34 Lite **[verified]**: `DeviceType=acc`, `~DeviceName=F34 Lite`,
`MachineType=101`, `LockCount=1`, `ReaderCount=2`, `AuxInCount=1`, `AuxOutCount=0`,
`~MaxUserCount=30` and `~MaxFingerCount=30` (hundreds: 3,000), `~MaxAttLogCount=20`
(tens of thousands: 200,000), `~ZKFPVersion=13` or `10` (follows the algorithm setting),
`MultiBioDataSupport=0:1:0:…` (fingerprint only), `MultiBioVersion=0:13.0:…` or
`0:10.0:…`, `DateFmtFunOn=0` (validity dates as `YYYYMMDD`), `SimpleEventType=1`
(merged event codes, §8.1), `LogIDFunOn=1`, `VerifyStyles=ff7f0000`.

### 3.3 Server configuration

```
POST /iclock/push?SN=<SN>
```

Answer, one `key=value` per line:

| Key | Meaning | Default on the device |
|---|---|---|
| `ServerVersion`, `ServerName` | free text | |
| `PushProtVer` | protocol version the server implements (§3.4) | `3.0.1` if absent |
| `RequestDelay` | seconds between two `getrequest` polls (command latency) | 30 |
| `ErrorDelay` | seconds before reconnecting after a network error (30–300 advised) | 30 |
| `Realtime` | `1`: upload every new record at once; `0`: batch by `TransTimes`/`TransInterval` | 1 |
| `TransTables` | tables uploaded automatically | `User Transaction` |
| `TransTimes`, `TransInterval` | batch schedule when `Realtime=0` | `12:30;14:30`, 2 min |
| `SessionID` | session id used in the token (§3.5) | |
| `TimeoutSec` | network timeout | 10 |
| `MultiBioDataSupport`, `MultiBioPhotoSupport` | biometric types the server accepts (§7) | |

For a home integration: `Realtime=1` and a short `RequestDelay`. **`RequestDelay=1` is
honoured**: the F34 Lite polls `getrequest` every second **[verified]**. Empty polls
are answered `OK` and are best not logged (86,400 a day).

### 3.4 Encryption: optional

- Protocol versions published: **3.0.1, 3.1.1, 3.1.2**. Encryption exists from **3.1.1**.
- Device and server each announce their version (`pushver` in the first request,
  `PushProtVer` in the server answer) and both **use the older one**.
- A server that answers `PushProtVer=3.0.1` (or omits it) therefore gets a **plain-text**
  session: no `/iclock/exchange`, no proprietary crypto library. **[verified]**: the
  F34 Lite announces `pushver=3.1.2`, accepts `PushProtVer=3.0.1` and never calls
  `/iclock/exchange` (the bodies are still protected by TLS, §1).
- Encrypted mode (not needed): RSA public-key exchange, then "factor" exchange, then a
  session key derived by an undocumented obfuscation step, plus a CRC32 signature.
- The device uses HTTPS or HTTP depending on the server address it was given.

### 3.5 Token

`token = hex(MD5(RegistryCode + SerialNumber + SessionID))`, sent as
`Cookie: token=…` on every later request. The server can recompute it to check that a
request comes from the registered device.

**[verified] not as documented on the F34 Lite**: its tokens (32 hex characters) match
no combination of RegistryCode, serial number, SessionID and the cookie `timestamp`
(MD5 / SHA-1 / SHA-256, any order, usual separators). The first token, sent with
`/iclock/push`, comes with `timestamp=YYYY-MM-DD-HH-MM-SS` and differs from the later
ones. Until the formula is known, authenticate the terminal by TLS + serial number
allow list + source address.

## 4. Uploads from the device

### 4.1 Real-time event: `table=rtlog`

One record per line:

```
time=2026-12-01 18:00:00<TAB>pin=12<TAB>cardno=0<TAB>sitecode=0<TAB>linkid=0<TAB>eventaddr=1<TAB>event=0<TAB>inoutstatus=0<TAB>verifytype=1<TAB>index=123
```

| Field | Meaning |
|---|---|
| `time` | local time of the device, `YYYY-MM-DD HH:MM:SS` |
| `pin` | user id (`0` when nobody was identified) |
| `cardno` | card number |
| `eventaddr` | door number (or the address of whatever raised the event) |
| `event` | event code, **same table as the C3 protocol** (§8.1) |
| `inoutstatus` | `0` in, `1` out (C3 uses `0` / `3`); the F34 Lite sends `0` for a granted verification, `1` for a refused one and `2` for door / device events **[verified]** |
| `verifytype` | verification mode code (§8.2): a plain code on the F34 Lite (`1` fingerprint, `200` other) **[verified]** |
| `index` | record index in the device log, +1 per event **[verified]**: a gap means a missed event |
| `linkid`, `sitecode`, `maskflag`, `temperature`, `convtemperature` | optional / model dependent (all `0` on the F34 Lite) |

Answer `OK`. **[verified]** Events that happen while no server answers are kept and
uploaded at the next connection, in order. Each `rtlog` record is followed by an
`rtstate` record. Example of an unknown finger on the F34 Lite:

```
time=…<TAB>pin=0<TAB>cardno=0<TAB>eventaddr=1<TAB>event=27<TAB>inoutstatus=1<TAB>verifytype=1<TAB>index=30<TAB>sitecode=0<TAB>linkid=0<TAB>maskflag=0<TAB>temperature=0<TAB>convtemperature=0
```

The event reaches the server within a second; the device clock may drift (4 s ahead
here), so keep both times or set the clock (§6.5).

### 4.2 Real-time status: `table=rtstate`

```
time=…<TAB>sensor=AABB<TAB>relay=CC<TAB>alarm=DDEEFFGGHHIIJJKK
```

- `sensor`: 2 bits per door (doors 1–4 in `AA`): `00` no sensor, `01` closed, `10` open.
- `relay`: 1 bit per door.
- `alarm`: one byte per door; bits: accidental opening, tamper, duress password, duress
  fingerprint, door-open timeout, mains failure, battery failure, reader removed.
- The F34 Lite adds a `door=` field (`00` / `01`) and sometimes sends two lines in one
  request **[verified]**.
- **[verified]** With no door sensor wired and *Door Sensor Type* left on its default,
  the terminal reports the door open (`sensor=02`) at start-up, then event `200` (door
  open) and `102` (door opened accidentally, alarm bit 1). Set *Door Sensor Type* to
  *None* when no sensor is wired. Changing the type does not clear an alarm already
  raised: `CONTROL DEVICE 02010000` does (`Return=0`, then event `7` "cancel alarm" and
  `rtstate` with `sensor=00`, `alarm=00…`).

### 4.3 Data created on the device: `table=tabledata`

When someone is enrolled at the keypad the device uploads the new records right away
(`TransTables=User Transaction`):

- `tablename=user`:
  `user uid=…<TAB>cardno=…<TAB>pin=…<TAB>password=…<TAB>group=…<TAB>starttime=…<TAB>endtime=…<TAB>name=…<TAB>privilege=…<TAB>disable=…<TAB>verify=…`
  **[verified]**: a super administrator created at the keypad was uploaded at once
  (`privilege=14`). **The password is sent in clear**: mask it in logs.
- `tablename=templatev10`:
  `templatev10 size=…<TAB>uid=…<TAB>pin=…<TAB>fingerid=…<TAB>valid=…<TAB>template=<base64>…`
  (`fingerid` 0–9, `+16` for a duress finger; `valid` 1 normal, 3 duress)
- `tablename=biodata`: unified templates (§7).
  `biodata pin=…<TAB>no=…<TAB>index=0<TAB>valid=1<TAB>duress=0<TAB>type=1<TAB>majorver=13<TAB>minorver=0<TAB>format=0<TAB>tmp=<base64>`
  **[verified]** on the F34 Lite (VX13.0): ten fingers enrolled at the keypad arrived
  1 s after the end of enrolment in two posts of `count=5`, one line per finger;
  `no` is the finger number (0–9, same order as `fingerid`), `index` stays 0 (one
  template per finger). The `user` record was uploaded again just after. The base64
  templates all start with the same header bytes (`apUB…`).
  **[verified 13/12]** on the F34 Lite in **VX10.0**: a finger enrolled at the keypad under
  UserID 1 arrived as one `templatev10` line (`pin=1`, `fingerid=6`, 686 bytes) about 1 s after
  the end of enrolment, **while the terminal's menu was still open**. Meanwhile every
  `DATA QUERY` (and `DATA UPDATE` / `DELETE`) is refused with `Return=-27` until the user is
  back on the home screen, so this upload is the only way to get the template at once: the
  integration takes it from there and does not query the terminal during an enrolment.

The server answers `<tablename>=<count received>`.

This gives a free, automatic backup of every fingerprint enrolled on the terminal.

**[verified 28/12]** on the F34 Lite (VX10.0): the terminal's menu refuses to enroll a finger it
already knows, even under another UserID (here the temporary UserID 1). To enroll a finger again,
delete its template from the terminal first; the integration does it (*Replace fingerprint*) and
writes the old template back if the enrolment does not end. The menu itself asks for a super
administrator, and the terminal refuses commands (`-27`) once it is open: the template cannot be
deleted after opening the menu, so another credential of an administrator must open it.

## 5. Commands from the server

1. The server queues commands.
2. On each poll (`GET /iclock/getrequest`) it returns all pending commands, one per line:
   `C:<CmdID>:<command>`. With nothing pending it answers `OK`.
3. The device executes them and posts the results to `/iclock/devicecmd`, one per line:
   `ID=<CmdID>&Return=<code>&CMD=<command type>`. `Return >= 0` is success (§8.3).

Latency is therefore bounded by `RequestDelay`. Door opening through the terminal is not
needed in the reference installation (the door is driven by another device), so only
administration commands are affected.

**[verified 13/12]** Writing one command at a time costs a full poll each (`RequestDelay=1`:
~1 s per write). The F34 Lite executes several commands given in one answer in order and
posts their results together, so the library queues all the writes of a synchronisation
(`ZKPush.batch()`, up to 40 per poll) and checks the results at the end: a new person with a
fingerprint went from ~10 s to a couple of seconds.

## 6. Command reference

### 6.1 Users and rights

| Command | Effect |
|---|---|
| `DATA UPDATE user CardNo=…<TAB>Pin=…<TAB>Password=…<TAB>Group=…<TAB>StartTime=…<TAB>EndTime=…<TAB>Name=…<TAB>Privilege=…` | create / update a user. `StartTime`/`EndTime` `0` = no limit. `Privilege`: 0 user, 2 enroller, 6 admin, 14 super admin. The integration writes 0 or 14 |
| `DATA UPDATE userauthorize Pin=…<TAB>AuthorizeTimezoneId=…<TAB>AuthorizeDoorId=…<TAB>DevID=…` | door rights. `AuthorizeDoorId` is a bit mask (door 1 = 1, door 2 = 2, …) |
| `DATA UPDATE templatev10 Pin=…<TAB>FingerID=…<TAB>Valid=…<TAB>Template=<base64>` | write a fingerprint (algorithm ≤ 10) |
| `DATA UPDATE biodata pin=…<TAB>no=…<TAB>index=…<TAB>valid=…<TAB>duress=…<TAB>type=1<TAB>majorver=…<TAB>minorver=…<TAB>format=0<TAB>tmp=<base64>` | write a unified template (§7) |
| `DATA DELETE userauthorize Pin=…` / `DATA DELETE templatev10 Pin=…[<TAB>FingerID=…]` / `DATA DELETE user Pin=…` | delete; the vendor deletes rights and templates **before** the user, like the C3 DLL |
| `DATA DELETE <table> *` | empty a table |
| `DATA DELETE biodata Pin=…<TAB>Type=1` | delete all fingerprints of a user (VX13.0) **[verified]**: `Return=0`, user and rights kept |

Card numbers are decimal strings, or `[%02x%02x%02x%02x]` (4 bytes) in hex form.

**[verified]** on the F34 Lite (VX10.0): 20 users (`DATA UPDATE user` with empty
`CardNo` and `Password`, `Group=1`, `Privilege=0`), their rights (`DATA UPDATE
userauthorize … AuthorizeTimezoneId=1 AuthorizeDoorId=1 DevID=1`) and 29 fingerprint
templates read from an MA500 backup (`DATA UPDATE templatev10 Pin=…<TAB>FingerID=…<TAB>Valid=1<TAB>Template=<base64>`)
were all accepted (`Return=0`); 40 then 29 commands in a single `getrequest` answer
each. `DATA COUNT` then reported `user=20`, `templatev10=29`, `userauthorize=21`.

### 6.2 Enrolment from the server

```
C:<id>:ENROLL_BIO type=1<TAB>no=<finger 0-9><TAB>pin=<user id><TAB>retry=3<TAB>overwrite=1
```

The terminal asks the user to place the finger; the new template is then uploaded
(§4.3). Fingers are numbered 0–9 from the left little finger to the right little finger
**[verified]** on the F34 Lite keypad enrolment screen: 0 left little, 1 left ring, 2 left middle,
3 left index, 4 left thumb, 5 right thumb, 6 right index, 7 right middle, 8 right ring, 9 right
little. A finger enrolled at the keypad is uploaded with this number (`no=` / `FingerID`), so on a
PUSH terminal the stored number *is* the physical finger.

### 6.3 Reading the device

| Command | Answer |
|---|---|
| `DATA COUNT <table> <cond>` | `POST /iclock/querydata?type=count…` with `<table>=<n>` |
| `DATA QUERY tablename=user,fielddesc=*,filter=*` | `POST /iclock/querydata?type=tabledata&tablename=user…`, records in the §4.3 format, split into packets (`packcnt`, `packidx`) |
| `DATA QUERY tablename=templatev10,…` / `tablename=transaction,…,filter=NewRecord` | same for templates / access log |
| `ACCOUNT transaction ContentType=tgz MaxIndex=0` | whole access log as a base64 `.tgz` |

The server answers each `querydata` packet with `<table>=<records received>`.

**[verified]** `DATA COUNT user` →
`POST /iclock/querydata?SN=…&type=count&cmdid=<id>&tablename=user&count=1&packcnt=1&packidx=1`
with body `user=20`, then the usual result line `ID=<id>&Return=0&CMD=DATA COUNT` on
`/iclock/devicecmd`.

**[verified]** `DATA QUERY tablename=user,fielddesc=*,filter=*` → `POST /iclock/querydata`
with the records in the §4.3 `user …` format (password in clear), then
`ID=<id>&Return=<number of records>&CMD=DATA QUERY`: for a query, `Return` is the record
count, not `0`.

### 6.4 Device control: `CONTROL DEVICE AABBCCDDEE`

Five hex bytes: `AA` action, `BB` door (`00` = all), then parameters, `EE` operator.

| `AA` | Action | Example |
|---|---|---|
| `01` | output: `CC` `01` lock / `02` aux, `DD` seconds (`FF` = stay open) | `01010105` = door 1 open 5 s |
| `02` | cancel alarm | `02010000` |
| `03` | restart the device | `03000000` |
| `04` | normal-open on / off | |
| `06` | lock / unlock door | |

### 6.5 Options

`SET OPTIONS key=value,…` / `GET OPTIONS key,…`: parameters are comma-separated
(no trailing comma). Useful keys:

| Key(s) | Effect |
|---|---|
| `WebServerIP`, `WebServerPort` | server address and port the terminal connects to |
| `IPAddress`, `GATEIPAddress`, `NetMask` | terminal network settings |
| `DateTime` | clock, in seconds in the packed ZK format (Appendix 5 of the vendor document); some devices then call `GET /iclock/rtdata?type=time`, to be answered with `DateTime=…,ServerTZ=+0100` |
| `ComPwd` | communication password |
| `Door1Drivertime`, `Door1SensorType`, `Door1Detectortime`, `Door1VerifyType`, … | door parameters (lock time, sensor type 0 none / 1 normally open / 2 normally closed, sensor delay, verification mode) |

Example: `C:399:SET OPTIONS WebServerIP=192.168.1.10,WebServerPort=8123`.

Changing `WebServerIP` / `WebServerPort` or the network settings can cut the terminal
off: it then never polls again and must be fixed at the keypad. Check that the new
address answers before sending the command.

## 7. Fingerprint algorithms (migration warning)

- `templatev10` only carries templates of algorithm **≤ 10.0**.
- Newer algorithms go through **unified templates** (`biodata`, `type=1`, with
  `majorver`/`minorver`). The 2021 document lists fingerprint versions 9.0, 10.3 and 12.0.
- The device announces what it supports in `~ZKFPVersion` and `MultiBioVersion` at
  registration.
- The **F34 Lite defaults to ZKFinger VX13.0 and can be switched to VX10.0 on the
  terminal** (*System > Fingerprint > Fingerprint Algorithm*, user manual §9.3). The
  MA500 (PullSDK) uses `templatev10`. Templates can only be copied between two terminals
  that use the same algorithm: set the F34 Lite to VX10.0 **before enrolling anyone** to
  reuse existing templates. **[verified]**: the setting exists on firmware 2.1.15 (web
  page too, §1), the terminal then reports `~ZKFPVersion=10` / `FPVersion=10`, and
  accepts MA500 `templatev10` templates as they are.
- **[verified] Cross-sensor matching is poor.** With MA500 templates copied as they are
  and the default 1:N threshold (`MThreshold=35`), only the **thumbs** were recognised
  on the F34 Lite; index, middle and ring fingers of the same person were refused
  (`event=27`) every time. Likely cause: the two optical sensors capture different
  areas, and thumbs, with the largest contact area, keep enough common minutiae.
  Lowering the 1:N threshold to 25 (the minimum offered) did not make them reliable
  either. Copying templates is therefore a stop-gap at best: **enrol fingers again on
  the new terminal** (they are uploaded to the server at once, §4.3). Once templates are
  not copied, nothing ties the F34 Lite to VX10.0: the reference terminal went back to
  VX13.0 and every finger is enrolled again.
- **[verified]** Switching the algorithm (VX13.0 → VX10.0 and back) **erases all users,
  templates and logs** in both directions; nothing is kept inactive. The 1:N threshold
  (`MThreshold`) is on the same web form and survives the switch.
- **No conversion between algorithms.** A template is a set of features computed by one
  algorithm, not an image; the terminal keeps no finger images. Moving from VX10.0 to
  VX13.0 later means enrolling every finger again (it could be driven from the server
  with `ENROLL_BIO`, one person at a time). The manual does not say whether existing
  templates are deleted or kept inactive when the setting changes **[assumed]**: back up
  all templates before switching.
- **VX10.0 vs VX13.0.** The F34 Lite datasheet gives identical figures for both
  (FAR ≤ 0.0001 %, FRR ≤ 0.01 %, under 0.5 s, 3,000 templates). VX13.0 is the default on
  recent terminals and may cope better with difficult fingers, but no figure supports it.
  VX10.0 keeps templates compatible with older terminals such as the MA500 and with the
  existing `templatev10` code. Recommendation: stay on VX10.0; try VX13.0 only if some
  fingers are poorly recognised in daily use.

## 8. Appendices

### 8.1 Event codes

The `event` values in `rtlog` use **the same numbering as the C3 real-time log** (see
`pyzkaccess_native.events.EventType`): 0–19 and 200–253 are normal events, 20–99 errors,
100–199 alarms. Codes already handled by the library keep their meaning (0, 1–42,
101–103, 200–255). Extra codes worth handling in a push transport:

| Code | Meaning |
|---|---|
| 44 / 45 | remote identification failed / timed out |
| 54 / 55 | battery low / replace battery |
| 61 | repeated verification |
| 62 | user disabled |
| 63 | door locked |
| 100 | tamper alarm **[verified]**: the F34 Lite posts it when its case is opened (the magnet of the tamper switch moves away) and at start-up while the case is open; the screen flashes an alert |
| 105 | connection to the server lost |
| 109 | reader removed |
| 207 | door opened by password |
| 209 | exit button pressed while locked |
| 214 | connected to the server |
| 224 | **doorbell pressed** — not posted by the F34 Lite when its bell key is pressed (no event received, 12/12); the key only drives the bell output. Bell settings: `POST /action/PCVistalk?act=10` (page `pc_doorset.html`), field `bell`: `255` off, `0` bell only, `1` video intercom only, `2` bell + video intercom (default); **[verified]** no event or upload of any kind in mode `0` or `2`. **[verified 12/12]** the F34 Lite has its intercom switched off: `menu.html` carries `VisualIntercomFunOn = ""` and `SipIntercomFunOn = ""`, and the "Intercomunicador" menu is hidden on the web page and on the terminal. The SIP pages still answer: `pc_sipAddressBook.html` (save `POST /action/MTRequest?type=addressbook`, multipart field `data` = JSON list `{group, ip, directCall}`) and `pc_sipCallQuickSet.html` (save `POST /action/MTRequest?type=callquick&IntercomCallMode=0|1`). A contact write answers `{"datatype":1}` but nothing is kept; `IntercomCallMode` is kept but has no effect. So the bell cannot be caught over SIP on this model. Also verified: with the main SIP account pointed at a listening SIP server (`act=2`, `ServerIPAddress` + `SIPPort`) and the terminal restarted, the F34 Lite sends no SIP packet at all (no REGISTER, nothing on a bell press). Other services: SSH (Dropbear 2022.83) on TCP **3718** when enabled in "Configuración de la seguridad", not port 22; the web credentials are refused there; TCP 53 also open |
| 233 / 234 | remote lock / unlock |

The vendor document notes that several codes are merged and mean the same thing: 0/14/17
(normal opening), 27/30/34 (unknown user), 20/31/50 (interval too short), 21/35/49
(outside time zone).

**[verified]** The F34 Lite announces `SimpleEventType=1` and uses the merged codes: an
**unknown finger is `event=27` with `verifytype=1`**, not 34. Tell card and finger apart
with `verifytype`. **A recognised finger is `event=3`** (listed by the vendor as
"multiple users open the door", merged with 15 / 203), with `pin=<user id>`,
`verifytype=1`, `inoutstatus=0` — not `0` as on the MA500. `3` is already in
`GRANTED_EVENTS`. Also seen: `206` (device start), `200` (door open), `102` (door opened
accidentally).

### 8.2 Verification modes (`verifytype`, `VerifyStyles`)

0 any, 1 fingerprint, 2 user id, 3 password, 4 card, 5 fingerprint or password,
6 fingerprint or card, 7 card or password, 8 user id + fingerprint, 9 fingerprint +
password, 10 card + fingerprint, 11 card + password, 12 fingerprint + password + card,
13 user id + fingerprint + password, 14 (user id or card) + fingerprint, 15+ face / vein
combinations, 200 other. Same values as `VerifyMode` for the C3 protocol.

### 8.3 Command return codes

`>= 0` success. Selected errors: `-1` send failed, `-2` no response, `-7` repeated
command, `-8` unauthorized connection, `-11` bad parameter, `-12` execution error,
`-13` unknown command, `-14` wrong Comm Key, `-18` storage full, `-26` empty fingerprint
template, `-27` template for an unknown user. **[verified 13/12]** the F34 Lite also answers
`-27` to every data command (query, update, delete) while its menu is open (enrolment at
the keypad); the same command succeeds once the user is back on the home screen. `-100` to `-400` mirror the PullSDK
internal errors.

## 9. Mapping to the PullSDK (C3) implementation

| Concept | PullSDK / C3 (PROTOCOL.md) | A&C PUSH |
|---|---|---|
| Connection | client → device, TCP 4370 | device → server, HTTP |
| Real-time events | polled (`0B`) | pushed (`rtlog`) |
| Event codes | `EventType` | same numbering |
| Users / rights / fingers | tables `user`, `userauthorize`, `templatev10` | same table names, text format |
| Read a table | `GETDATA` (`08`) | `DATA QUERY` → `querydata` |
| Write / delete | `07` / `09` | `DATA UPDATE` / `DATA DELETE` |
| Count | `0A` | `DATA COUNT` |
| Restart | control `05` | `CONTROL DEVICE 03000000` |
| Enrolment | keypad only | keypad or `ENROLL_BIO` from the server |
| Command latency | immediate | up to `RequestDelay` seconds |
| Authentication | Comm password | TLS + serial number allow list (token formula unknown, §3.5) |
| Unknown finger | event 34 | event 27 + `verifytype=1` (merged codes) |

## 10. Open questions (to check on a real terminal)

- Token formula (§3.5).
- Why a granted verification is `event=3` rather than `0` (group / verification-mode
  setting?).
- Writing a VX13.0 template back with `DATA UPDATE biodata` (upload is verified, §4).
- Why `userauthorize` counts one more record than `user` after the copy.
- Remote first set-up, needed for a discovery + configuration wizard:
  - the web page calls are known (§1, *Web page*) but undocumented: they may change
    between firmware versions;
  - **[verified] the F34 Lite in A&C PUSH does not answer the UDP 65535 search of C3
    panels** (`CallSecurityDevice`, framed or plain, broadcast to `255.255.255.255` and to
    the subnet, answers looked for on the source port and on 65535): nothing came back.
    TCP 4370 is closed in PUSH mode. What does identify it: its **MAC address starts with
    `00:17:61`** (ZKTeco, already matched by DHCP discovery), its web server on 80/443
    (`302` to `login.html`, title `Smart Webserver`, cookie `-webcomm-session-`), and,
    once logged in, `deviceinfo.html`. The vendor's own software (ZKBio CVAccess, manual
    §21) has the server address typed on the terminal first and only then searches for it.
  - not tried yet: submitting *Device Type Settings* from a script (wipes the terminal).
- Load on the terminal with `RequestDelay=1` over days (it works; long-term effect
  unknown).
- Whether the standalone TCP 4370 port and PUSH can run at the same time.
