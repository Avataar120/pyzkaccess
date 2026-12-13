"""Constants of the ZKAccess Native integration."""
from __future__ import annotations

DOMAIN = "zkaccess_native"

CONF_POLL_INTERVAL = "poll_interval"
CONF_OPEN_SECONDS = "open_seconds"
CONF_SYNC_CLOCK = "sync_clock"
#: Real-time log record format: "auto" (detected, then remembered), "16" or "36" bytes.
CONF_RTLOG_FORMAT = "rtlog_format"
RTLOG_FORMATS = ("auto", "16", "36")

DEFAULT_PORT = 4370

#: How the integration talks to the device: PullSDK (it polls the device on TCP 4370) or
#: PUSH (the terminal connects to Home Assistant's PUSH server).
CONF_PROTOCOL = "protocol"
PROTOCOL_PULL = "pullsdk"
PROTOCOL_PUSH = "push"
CONF_SERIAL = "serial"
CONF_PUSH_PORT = "push_port"
DEFAULT_PUSH_PORT = 8088
#: PUSH: tables re-read at least this often (they are re-read at once when the terminal
#: reports a change).
PUSH_SNAPSHOT_REFRESH_SECONDS = 600
#: PUSH set-up: how long the wizard waits for the terminal (restart, first contact).
PUSH_RESTART_TIMEOUT_SECONDS = 150
PUSH_CONTACT_TIMEOUT_SECONDS = 90
#: PUSH: login of the terminal's web page, kept to change its settings later and to repair it
CONF_WEB_USER = "web_user"
CONF_WEB_PASSWORD = "web_password"
#: PUSH set-up: entry whose people are copied once the new terminal is set up (then removed)
CONF_COPY_FROM = "copy_from"
#: PUSH: a terminal that has not called for this long gets a (fixable) repair issue
PUSH_ISSUE_SECONDS = 10 * 60
DEFAULT_POLL_INTERVAL = 1.0  # seconds between two real-time log polls
POLL_INTERVAL_MIN = 0.3
POLL_INTERVAL_MAX = 3.0
DEFAULT_OPEN_SECONDS = 5
DEFAULT_SYNC_CLOCK = True
DEFAULT_RTLOG_FORMAT = "auto"

#: How often the user / template / authorization tables are re-read (seconds).
SNAPSHOT_REFRESH_SECONDS = 30
RETRY_MIN_SECONDS = 5  # first wait after a failed connection, doubled after each failure
RETRY_MAX_SECONDS = 60
#: How long the enrollment wizard waits for a new fingerprint (seconds).
ENROLL_TIMEOUT_SECONDS = 300
#: PUSH terminals (F34 Lite...): the finger is enrolled on the terminal's menu under this
#: temporary UserID, then moved to the person's UserID and the temporary one deleted.
#: Never a person's UserID in category numbering (UserIDs start at 10).
PUSH_ENROLL_PIN = 1
#: The new template must stay in place this long before it is moved (the terminal uploads
#: the user record again just after the template, when the user leaves the menu).
PUSH_ENROLL_SETTLE_SECONDS = 4
IDENTIFY_TIMEOUT_SECONDS = 60  # per step of a finger identification
# Step 2 (fingerprints isolated): the MA500 needs up to about 45 s to match the copies.
IDENTIFY_STEP2_TIMEOUT_SECONDS = 90
# Temporary UserIDs used to tell apart the fingers of one UserID during an identification:
# each template gets its own UserID, without access rights. Hidden from the panel.
IDENTIFY_PINS = range(9990, 10000)
# The device keeps one card number per UserID. The second card of a category lives on an
# extra UserID (category numbering only): 9000 + the category's UserID, e.g. 9100 = second
# card of UserID 100. Same person, category and access rights. Not for person 99: 9990-9999
# are the identification's temporary UserIDs.
CARDS_PER_CATEGORY = 2
EXTRA_CARD_BASE = 9000
# The device reports a door opened for a phone as a remote opening within this delay.
PHONE_ECHO_SECONDS = 10
# Maintenance: the reader is rebooted every night (after the clock sync and backup), and when
# its median response time, measured every hour, exceeds the threshold (at most every 6 h).
SLOW_THRESHOLD_SECONDS = 0.5
SLOW_RESTART_COOLDOWN_SECONDS = 6 * 3600
RESTART_WAIT_SECONDS = 25  # no reconnection attempt while the device boots
# Repairs: a device unreachable for this long, or rebooted for slowness this often in 24 h.
UNREACHABLE_ISSUE_SECONDS = 30 * 60
SLOW_RESTARTS_ISSUE_COUNT = 2
#: Number of access events kept for the activity log.
HISTORY_SIZE = 500

#: Fired on the event bus for every access event.
EVENT_ACCESS = f"{DOMAIN}_access"

# Event entity types / ``result`` field of the access event.
RESULT_GRANTED = "granted"   # the device released the door
RESULT_ACTION = "action"     # a known credential of a category that does not drive the relay
RESULT_DENIED = "denied"
RESULT_OTHER = "other"       # remote opening, alarm, door status...

# Numbering modes.
NUMBERING_CATEGORY = "category"  # UserID = person number + category digit
NUMBERING_PLAIN = "plain"        # one UserID per person, no categories

# Category types (the digit 0 is always "open").
CATEGORY_TYPES = ("open", "close", "lock", "unlock", "arm", "disarm", "custom", "toggle")
#: Entity states that count as "inactive" for a toggle category (anything else is "active").
TOGGLE_INACTIVE_STATES = ("off", "unlocked", "disarmed", "closed", "not_home", "idle", "unavailable", "unknown")
DEFAULT_CATEGORIES = {"0": {"type": "open", "name": "Open", "relay": True, "second": None}}
DEFAULT_SECOND_WINDOW = 5.0

#: How long a phone pairing waits for a tag scan (seconds).
PHONE_PAIR_TIMEOUT_SECONDS = 120

PANEL_URL = "zkaccess-native"
STATIC_URL = f"/{DOMAIN}_static"
