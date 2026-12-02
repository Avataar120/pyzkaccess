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

No device has been tested yet: everything below is **[documented]** unless marked
otherwise.

---

## 1. Overview

- The **device is the HTTP client**, the integration is the **server**. Every exchange
  is started by the device: it uploads data as soon as it has some, and it polls the
  server for pending commands.
- Plain HTTP/1.1 over TCP. The server address and port are typed on the device (menu
  *COMM. > Cloud Server Settings*, IP address or `http://` domain + port).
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
  name. For a home server, give a LAN IP address (reserve it in DHCP), not a domain name,
  so the device stays on plain HTTP.
- An icon appears in the top-right corner of the standby screen once the server answers.
- This first set-up cannot be done remotely: the device only polls a server it already
  knows. The web page probably uses HTTP calls that could be scripted, but they are not
  documented **[assumed]**. Afterwards the address can be changed with `SET OPTIONS`
  (§6.5).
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

The doc says the device registers again on every connection.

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

For a home integration: `Realtime=1` and a short `RequestDelay` (a few seconds).

### 3.4 Encryption: optional

- Protocol versions published: **3.0.1, 3.1.1, 3.1.2**. Encryption exists from **3.1.1**.
- Device and server each announce their version (`pushver` in the first request,
  `PushProtVer` in the server answer) and both **use the older one**.
- A server that answers `PushProtVer=3.0.1` (or omits it) therefore gets a **plain-text**
  session: no `/iclock/exchange`, no proprietary crypto library.
- Encrypted mode (not needed): RSA public-key exchange, then "factor" exchange, then a
  session key derived by an undocumented obfuscation step, plus a CRC32 signature.
- The device uses HTTPS or HTTP depending on the server address it was given.

### 3.5 Token

`token = hex(MD5(RegistryCode + SerialNumber + SessionID))`, sent as
`Cookie: token=…` on every later request. The server can recompute it to check that a
request comes from the registered device. The exact concatenation (separators, order)
must be checked on a device **[assumed]**.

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
| `inoutstatus` | `0` in, `1` out (C3 uses `0` / `3`) |
| `verifytype` | verification mode code (§8.2); newer firmware may send a bit string instead |
| `index` | record index in the device log |
| `linkid`, `sitecode`, `maskflag`, `temperature` | optional / model dependent |

Answer `OK`. Events older than ~15 s (network delays) still come through this table.

### 4.2 Real-time status: `table=rtstate`

```
time=…<TAB>sensor=AABB<TAB>relay=CC<TAB>alarm=DDEEFFGGHHIIJJKK
```

- `sensor`: 2 bits per door (doors 1–4 in `AA`): `00` no sensor, `01` closed, `10` open.
- `relay`: 1 bit per door.
- `alarm`: one byte per door; bits: accidental opening, tamper, duress password, duress
  fingerprint, door-open timeout, mains failure, battery failure, reader removed.

### 4.3 Data created on the device: `table=tabledata`

When someone is enrolled at the keypad the device uploads the new records right away
(`TransTables=User Transaction`):

- `tablename=user`:
  `user uid=…<TAB>cardno=…<TAB>pin=…<TAB>password=…<TAB>group=…<TAB>starttime=…<TAB>endtime=…<TAB>name=…<TAB>privilege=…<TAB>disable=…<TAB>verify=…`
- `tablename=templatev10`:
  `templatev10 size=…<TAB>uid=…<TAB>pin=…<TAB>fingerid=…<TAB>valid=…<TAB>template=<base64>…`
  (`fingerid` 0–9, `+16` for a duress finger; `valid` 1 normal, 3 duress)
- `tablename=biodata`: unified templates (§7).

The server answers `<tablename>=<count received>`.

This gives a free, automatic backup of every fingerprint enrolled on the terminal.

## 5. Commands from the server

1. The server queues commands.
2. On each poll (`GET /iclock/getrequest`) it returns all pending commands, one per line:
   `C:<CmdID>:<command>`. With nothing pending it answers `OK`.
3. The device executes them and posts the results to `/iclock/devicecmd`, one per line:
   `ID=<CmdID>&Return=<code>&CMD=<command type>`. `Return >= 0` is success (§8.3).

Latency is therefore bounded by `RequestDelay`. Door opening through the terminal is not
needed in the reference installation (the door is driven by another device), so only
administration commands are affected.

## 6. Command reference

### 6.1 Users and rights

| Command | Effect |
|---|---|
| `DATA UPDATE user CardNo=…<TAB>Pin=…<TAB>Password=…<TAB>Group=…<TAB>StartTime=…<TAB>EndTime=…<TAB>Name=…<TAB>Privilege=…` | create / update a user. `StartTime`/`EndTime` `0` = no limit. `Privilege`: 0 user, 2 enroller, 6 admin, 14 super admin |
| `DATA UPDATE userauthorize Pin=…<TAB>AuthorizeTimezoneId=…<TAB>AuthorizeDoorId=…<TAB>DevID=…` | door rights. `AuthorizeDoorId` is a bit mask (door 1 = 1, door 2 = 2, …) |
| `DATA UPDATE templatev10 Pin=…<TAB>FingerID=…<TAB>Valid=…<TAB>Template=<base64>` | write a fingerprint (algorithm ≤ 10) |
| `DATA UPDATE biodata pin=…<TAB>no=…<TAB>index=…<TAB>valid=…<TAB>duress=…<TAB>type=1<TAB>majorver=…<TAB>minorver=…<TAB>format=0<TAB>tmp=<base64>` | write a unified template (§7) |
| `DATA DELETE userauthorize Pin=…` / `DATA DELETE templatev10 Pin=…[<TAB>FingerID=…]` / `DATA DELETE user Pin=…` | delete; the vendor deletes rights and templates **before** the user, like the C3 DLL |
| `DATA DELETE <table> *` | empty a table |

Card numbers are decimal strings, or `[%02x%02x%02x%02x]` (4 bytes) in hex form.

### 6.2 Enrolment from the server

```
C:<id>:ENROLL_BIO type=1<TAB>no=<finger 0-9><TAB>pin=<user id><TAB>retry=3<TAB>overwrite=1
```

The terminal asks the user to place the finger; the new template is then uploaded
(§4.3). Fingers are numbered 0–9 from the left little finger to the right little finger.

### 6.3 Reading the device

| Command | Answer |
|---|---|
| `DATA COUNT <table> <cond>` | `POST /iclock/querydata?type=count…` with `<table>=<n>` |
| `DATA QUERY tablename=user,fielddesc=*,filter=*` | `POST /iclock/querydata?type=tabledata&tablename=user…`, records in the §4.3 format, split into packets (`packcnt`, `packidx`) |
| `DATA QUERY tablename=templatev10,…` / `tablename=transaction,…,filter=NewRecord` | same for templates / access log |
| `ACCOUNT transaction ContentType=tgz MaxIndex=0` | whole access log as a base64 `.tgz` |

The server answers each `querydata` packet with `<table>=<records received>`.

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
  reuse existing templates. Whether a template captured on another sensor model matches
  reliably still has to be checked **[assumed]**.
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
| 100 | tamper alarm |
| 105 | connection to the server lost |
| 109 | reader removed |
| 207 | door opened by password |
| 209 | exit button pressed while locked |
| 214 | connected to the server |
| 224 | **doorbell pressed** |
| 233 / 234 | remote lock / unlock |

The vendor document notes that several codes are merged and mean the same thing: 0/14/17
(normal opening), 27/30/34 (unknown user), 20/31/50 (interval too short), 21/35/49
(outside time zone).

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
template, `-27` template for an unknown user. `-100` to `-400` mirror the PullSDK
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
| Authentication | Comm password | registration code + MD5 token, server-side allow list |

## 10. Open questions (to check on a real terminal)

- Exact token concatenation and whether the F34 Lite rejects a server announcing 3.0.1.
- F34 Lite `PushVersion`, `~ZKFPVersion` and `MultiBioVersion` values.
- Whether the VX10.0 setting is present on shipped firmware, and whether MA500
  templates copied to it are recognised.
- What happens to stored templates when the algorithm is switched VX10.0 → VX13.0 and
  back.
- Remote first set-up, needed for a discovery + configuration wizard:
  - the HTTP calls behind the web page's *Device Type Settings* and *Cloud Service
    Setup* (undocumented, may change between firmware versions);
  - whether the terminal answers the UDP 65535 discovery already used for C3 panels, and
    whether that channel can set anything. The vendor's own software (ZKBio CVAccess,
    manual §21) has the server address typed on the terminal first and only then
    searches for it.
- Whether `verifytype` is a plain code or the newer bit string on this firmware.
- Behaviour of `RequestDelay` below 5 s (load on the terminal).
- Whether the standalone TCP 4370 port and PUSH can run at the same time.
