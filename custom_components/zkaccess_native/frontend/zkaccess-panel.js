/*
 * ZKAccess Native: access control management panel for Home Assistant.
 *
 * One vanilla web component, no build step. It talks to the integration
 * through its admin-only WebSocket API (zkaccess_native/*).
 * Texts are in English by default; other languages come from I18N below.
 */

const DOMAIN = "zkaccess_native";
// zkenroll-agent: USB fingerprint reader of the PC the panel is open on (listens on this PC only).
const AGENT_URL = "http://127.0.0.1:47120";
const AGENT_RUNNING = ["starting", "place_finger", "other_finger", "lift_finger"];
const AGENT_SEEN = "zkaccess_native.agent_seen";
const LAST_READER = "zkaccess_native.enroll_reader";
const AGENT_MIN_VERSION = "0.3.0";
const AGENT_DOWNLOAD = "https://github.com/Avataar120/pyzkaccess/releases/latest/download/zkenroll-agent.exe";
const DRIVER_URL = "https://www.zkteco.com/en/ZKFingerSDKforWindows/ZKFinger-SDK-for-Windows";
const versionBelow = (a, b) => {
  const x = String(a || "0").split(".").map(Number), y = String(b).split(".").map(Number);
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0);
  return false;
};

// Physical fingers, ZKTeco order: 0 = left little ... 4 = left thumb, 5 = right thumb ... 9 = right little.
const FINGER_KEYS = ["little", "ring", "middle", "index", "thumb", "thumb", "index", "middle", "ring", "little"];
const FINGER_HEIGHT = { little: 70, ring: 92, middle: 102, index: 94, thumb: 62 };
const CATEGORY_TYPES = ["open", "close", "lock", "unlock", "arm", "disarm", "custom", "toggle"];
const PALETTE = ["#0f766e", "#1e40af", "#b45309", "#7c3aed", "#be185d", "#0369a1", "#4d7c0f", "#a16207", "#475569", "#9f1239"];

const I18N = {
  en: {
    title: "Access control", device: "Device", connected: "Connected", disconnected: "Disconnected",
    tab_people: "People", tab_activity: "Activity", tab_door: "Door", tab_settings: "Settings",
    people: "people", fingerprints: "fingerprints", cards: "cards", search: "Search a name or number",
    learn_card: "Learn a card", new_person: "+ New person", person: "Person", person_no: "Person #{n}",
    categories_col: "Categories (fingerprints)", card: "Card", code: "Code", last_access: "Last access",
    access: "Access", active: "Active", disabled: "Disabled", yes: "Yes", none: "—", never: "Never",
    unassigned: "Unassigned",
    unassigned_help: "UserIDs stored in the device that don't follow the “person + category” numbering (e.g. created on the keypad).",
    assign: "Assign to a person…", delete: "Delete", cancel: "Cancel", save: "Save", done: "Done", close: "Close",
    back: "← People", access_enabled: "Access enabled", admin: "Admin", admin_of: "Administrator ({r})", admin_help: "May open the menu of these readers with any of their fingerprints, cards or codes", fingerprints_title: "Fingerprints",
    fingers_help: "Each enrolled finger belongs to a category. Click a free finger to enroll it, or an enrolled finger to change its category, replace it or delete it.",
    replace_fingerprint: "Replace fingerprint",
    replace_help: "The current fingerprint keeps working until the new one is saved.",
    replace_help_reader: "A reader refuses a finger it already knows: the current fingerprint is first removed from this reader, and put back if the enrollment does not go to its end.",
    replace_preparing: "Removing the current fingerprint from the reader… Wait before opening its menu.",
    replace_menu: "This fingerprint opens the terminal's menu and is removed from it meanwhile. To open the menu, use instead: {l}.",
    menu_card: "card", menu_code: "keypad code",
    replace_restored: "The previous fingerprint is being put back on the reader.",
    replace_formats: "Only the format of the chosen reader is replaced: the fingerprint in another format (ZKFinger V10 / V13) stays as it is.",
    left_hand: "Left hand", right_hand: "Right hand",
    finger_little: "Little", finger_ring: "Ring", finger_middle: "Middle", finger_index: "Index", finger_thumb: "Thumb",
    left: "Left", right: "Right", finger_full: "{side} {finger}", category: "Category", delete_fingerprint: "Delete fingerprint",
    unplaced: "Fingerprints not placed on the hand",
    unplaced_help: "Enrolled on the keypad: tell which finger it is so it shows on the hand.",
    place_on: "Finger", slot: "UserID {u} · slot {s}",
    categories_of: "Categories", user_id: "UserID", relay: "Reader opens its lock", relay_yes: "Yes", relay_no: "No (Home Assistant only)",
    relay_help: "“Reader opens its lock”: the reader itself releases the lock wired to it (event “granted”). Unchecked, the reader refuses on purpose and only Home Assistant reacts (event “action”). Automations work either way: react to both.",
    creds_title: "Cards and keypad codes",
    creds_help: "Up to {n} cards and one code per category. On the keypad, the code is typed after the UserID, so the same code can be reused in every category.",
    creds_help_extra: "The device keeps one card per UserID: card 2 is stored on UserID 9000 + the category's UserID (e.g. 9100 for 100), with the same access rights.",
    card_n: "Card {n}", card_slot: "Card slot", first_free: "First free slot", card_on_uid: "UserID {u}",
    replace: "Replace", remove: "Remove", set_code: "Set a code", change: "Change", code_set: "Set (••••)",
    identity: "Identity", name: "Name (stored in the device)", person_number: "Person number",
    ha_person: "Home Assistant person", no_ha_person: "— none —",
    recent: "Recent activity", delete_person: "Delete person",
    delete_person_help: "Also deletes the UserIDs {ids}, their fingerprints, cards, codes and access rights. A backup is made first.",
    delete_person_btn: "Delete {name}…",
    confirm_delete_person: "Delete {name} and all their credentials?",
    add_fingerprint: "Add a fingerprint", category_of_finger: "Category of this finger",
    no_relay_note: "With “{c}” the reader does not open its own lock: only Home Assistant reacts.",
    on_keypad: "On the device keypad, type:", admin_code: "admin code", add: "backup fingerprint",
    place_finger: "place the finger <b>3 times</b>", eq_person_cat: "= person <b>{p}</b> + category <b>{d} ({c})</b>",
    start: "Start", waiting: "Waiting for the new fingerprint on the device…", enrolled: "Fingerprint enrolled.",
    timeout: "No new fingerprint after 5 minutes. Try again.",
    push_on_terminal: "On the terminal:", push_menu: "Menu (M/OK)", push_users: "User Mgt.", push_new: "New User",
    push_user_id: "User ID", push_finger: "Fingerprint", push_any_finger: "any finger",
    push_back: "then go back to the home screen (Back key) to save",
    push_note: "As soon as the fingerprint is saved on the terminal, Home Assistant moves it to <b>{f}</b> of {who} and deletes UserID {t}.",
    push_moving: "Fingerprint seen on UserID {t}: moving it…", enroll_error: "The fingerprint could not be moved: {e}",
    card_wait: "Present the card to the reader…", card_detected: "Card detected", unknown_to_device: "Unknown to the device",
    enter_card: "…or type the card number", card_missing: "Present a card on the reader or type its number.", write_device: "Write to device",
    code_title: "Keypad code — {c}", code_label: "Code (1 to 6 digits)",
    new_person_title: "New person", number_auto: "Number (empty = next free)",
    assign_title: "Assign UserID {u}", existing_person: "Existing person", new_number: "New person number",
    fs_title: "Fingerprints not recognised, last 7 days", fs_since: "Fingerprints not recognised, since {t}",
    fs_detail: "{f} of {n} attempts", fs_none: "No finger presented", fs_unattributed: "{n} not attributed",
    fs_help: "A reader does not say whose finger it failed to recognise. A failure is attributed to the person let in on the same door within the next 15 seconds; the name is then shown with a question mark.",
    probable: "({p} ?)",
    filter_all: "All", filter_open: "Openings", filter_actions: "Actions", filter_denied: "Denied",
    everyone: "Everyone", all_readers: "All readers", reader: "Reader", live: "Live", assign_card: "Assign card…",
    res_granted: "Opened", res_action: "Action", res_denied: "Denied", res_other: "Device",
    method_fingerprint: "fingerprint", method_card: "card", method_code: "keypad code", method_remote: "remote", method_other: "other",
    second_presentation: "second presentation", unknown_card: "Unknown card", unknown_user: "UserID {u}",
    door_n: "Door {n} — lock relay", door_sensor: "Door sensor", relay_state: "Relay", alarm: "Alarm",
    not_wired: "Not wired", open_state: "Open", closed_state: "Closed", alarm_none: "None", alarm_on: "Alarm",
    open_for: "Open for", open_door: "Open door", hold_open: "Hold open", close_door: "Close",
    remote_note: "Remote openings show in the activity log. Automations can use the “Open door” button entity and the zkaccess_native.open_door action.",
    door_settings: "Door settings", written_device: "(written to the device)",
    relay_seconds: "Relay activation time (s)", sensor_type: "Door sensor", sensor_0: "None", sensor_1: "Normally open", sensor_2: "Normally closed",
    alarm_delay: "Alarm when left open for (s)", verify_mode: "Verification mode (device value)",
    free_passage: "Free-passage time zone (0 = none)", close_and_lock: "Relock as soon as the door closes",
    save_device: "Save to device", clock: "Device clock", sync_now: "Sync now", device_info: "Device",
    model: "Machine type", firmware: "Firmware", doors: "Doors", cancel_alarm: "Cancel alarm",
    cancel_alarm_help: "Stops the device alarm (tamper, door forced…).",
    action_categories: "Action categories",
    categories_help: "UserID = person number (2 digits) + category digit. E.g. person 12 + category 3 = UserID 123. Automations react to “category” in the access event.",
    second_help: "Second presentation: the category action runs at once; presenting the same card or finger again within the delay also runs the second category (gesture: double).",
    digit: "Digit", type: "Type", display_name: "Display name", second_pres: "Second presentation", used_by: "Used by",
    unused: "— unused —", type_open: "Open", type_close: "Close", type_lock: "Lock", type_unlock: "Unlock",
    type_arm: "Arm", type_disarm: "Disarm", type_custom: "Custom", fixed: "(fixed)", within: "Delay (s)",
    numbering: "Numbering", numbering_category: "Person + category (UserID = person × 10 + category)",
    numbering_plain: "One UserID per person (no categories)",
    backups: "Backups",
    backups_help: "People, fingerprints, cards, access rights and time zones. Contains biometric data: stored in the Home Assistant configuration folder and included in its backups.",
    on_change: "On every change", nightly: "Every night", keep: "Keep", backup_now: "Back up now",
    download: "Download", restore: "Restore…", import_file: "Import a file…",
    restore_title: "Restore {name}", merge: "Merge (add and update)", replace_all: "Replace (exact copy)",
    restore_help: "A backup of the current state is made first.",
    general: "General", notify_keypad: "Notify when a user is added on the keypad",
    sync_readers: "Keep the other readers in sync (users, cards, codes, rights; fingerprints only to readers with the same algorithm)",
    sync_with: "Synced with", sync_no_fp: "no fingerprints", sync_numbering_warn: "A reader uses a different numbering scheme and cannot be synced.",
    autosave: "Changes are saved at once.",
    maintenance: "Maintenance", nightly_restart: "Reboot the reader every night at 04:00 (after the clock sync and backup)",
    slow_restart: "Reboot the reader when it answers slowly (over 0.5 s, measured every hour; at most every 6 h)",
    rt_history: "Response time history", rt_24h: "24 h", rt_7d: "7 days", rt_30d: "30 days", rt_1y: "1 year",
    rt_threshold: "reboot threshold {s} s", rt_no_data: "No measurement in this period yet.", rt_loading: "Loading…",
    rt_no_recorder: "The history needs the Recorder integration (and the response time sensor enabled).",
    rt_summary: "{n} measurements · median {m} s · max {x} s", rt_summary_stats: "average {m} s · max {x} s",
    rt_band: "line: hourly average · band: min–max", rt_band_day: "line: daily average · band: min–max",
    rt_restart: "Reader rebooted ({r})", rt_restarts: "dashed lines: reader reboots",
    response_time: "Response time", not_measured: "not measured yet", measure_now: "Measure now", restart_device: "Reboot the reader",
    restart_confirm: "Reboot the reader now? It is unavailable for about 25 seconds (no access during that time); data and lock are untouched.",
    restart_sent: "Reboot sent: back in about 25 s", response_measured: "Response time: {s} s",
    last_restart: "last reboot {t} ({r})", restart_nightly: "nightly", restart_slow: "slow device", restart_button: "button",
    restart_service: "action", restart_panel: "panel",
    panel_title: "Name in the sidebar (empty = default)", poll_interval: "Reader polling interval (s)", poll_help: "How often the device's real-time log is read: shorter reacts faster, longer loads the device less (0.3 to 3 s).",
    saved: "Saved", error: "Error", loading: "Loading…", no_device: "No ZKAccess device is configured.",
    reason_change: "Change detected", reason_nightly: "Nightly", reason_manual: "Manual",
    phones: "Phones", phones_help: "A phone that scans one of the NFC tags declared in Settings acts like a badge of the chosen category.",
    pair_phone: "Pair a phone", no_phone: "No phone", pair_title: "Pair a phone",
    pair_wait: "Scan one of the declared NFC tags with the phone to pair (2 minutes)…", paired: "Phone paired: {n}",
    pair_timeout: "No tag scanned within 2 minutes.", pair_no_tag: "Declare an NFC tag in Settings first.",
    method_phone: "phone", enabled_lbl: "Enabled",
    tags: "NFC tags (phones)", tags_help: "Home Assistant tags that act as readers: a paired phone scanning one is checked like a badge. Create tags in Settings → Tags.",
    no_tags: "No tag in Home Assistant yet (Settings → Tags).", door_lbl: "Door",
    type_toggle: "Toggle (by state)", toggle_entity: "Entity", toggle_on: "When active →", toggle_off: "When inactive →",
    toggle_help: "Toggle: one presentation, Home Assistant picks the category from the state of an entity (active = on, locked, armed…).",
    clock_offset: "Offset before the last sync: {s} s",
    on_hand: "Finger on the hand", not_placed: "— not placed —", nfc_tag: "NFC tag “{n}”", reload: "Reload from the device",
    confirm: "Confirm",
    cat_active: "Active", cat_active_help: "Switch a category off for this person: the device refuses its fingers, card and code, and Home Assistant treats them as denied.",
    identify: "Identify a finger", identify_title: "Identify a finger",
    identify_existing: "Already enrolled? Identify it on the reader",
    identify_note: "While identifying, the reader is only used to recognize the finger: its accesses run no automation and are not logged (stops after 60 s without a finger). The device itself may still drive its own lock output.",
    identify_wait: "Place the finger on the reader…",
    identify_unknown: "The reader does not know this finger. Try another finger, or enroll it.",
    identify_isolating: "UserID {u} has several fingerprints: separating them on the device…",
    identify_again: "Place the same finger on the reader again.",
    identify_notyet: "Not recognized yet (the reader can take up to about 45 s): place the same finger again.",
    identify_other: "That was not the same finger: place the finger from the first step again.",
    identify_restoring: "Putting the fingerprints back…",
    identify_found: "Fingerprint found", identify_found_of: "{name} · UserID {u} · slot {s}",
    identify_wrong_person: "This finger belongs to {name} ({finger}). Identification stopped.", identify_wrong_person_any: "This finger belongs to {name}. Identification stopped.", identify_current: "Current finger: <b style=\"font-weight:500\">{finger}</b>", finger_unassigned: "not assigned", identify_category: "Category: <b style=\"font-weight:500\">{c}</b>",
    identify_next: "Identify another finger", identify_timeout: "No finger within 60 s.", identify_cancelled: "Identification cancelled.",
    identify_error: "Identification failed: {e}",
    tab_assign: "To assign", tab_devices: "Devices",
    st_ok: "Up to date", st_pending: "Being written", st_isolated: "Reader isolated", st_new: "Reader not aligned yet",
    st_missing_format: "Not enrolled in this reader's format", st_none: "Reader without fingerprints",
    alert_isolated: "{n} reader(s) isolated: nothing is written to them until they are aligned on Home Assistant (Devices tab).",
    alert_missing: "{n} finger(s) are not known in every format (ZKFinger V10 / V13): enroll them once on a reader of the missing format.",
    alert_assign: "{n} item(s) were added on a reader without a request from Home Assistant: assign them or delete them.",
    alert_unplaced: "{n} finger(s) to specify: tell which finger each one is.",
    see: "See", online: "Online",
    act_sync: "Syncing", act_enrollment: "Enrollment",
    act_identification: "Identification", act_journal: "Putting back",
    reader_for_enroll: "Reader to enroll on", reader_for_identify: "Reader to place the finger on", reader_unavailable: "not available ({r})",
    enroll_spread: "Fingerprint saved in Home Assistant: sending it to the readers…",
    enroll_spread_done: "Fingerprint on every reader of its format.",
    enroll_preparing: "Preparing the reader (creating UserID {u})… You can already type * #, the admin code and 3; type the UserID once this message is gone.",
    enroll_prep_error: "The reader could not be prepared: {e}",
    keypad_note: "The reader asks for the finger 3 times. Home Assistant picks up the new fingerprint by itself and sends it to the other readers.",
    usb_reader: "USB reader of this PC", usb_ready: "ZKFinger V10 · ready", usb_checking: "looking for zkenroll-agent…",
    usb_st_absent: "not set up on this PC", usb_st_unpaired: "this page is not allowed yet", usb_st_old: "agent to update",
    usb_st_driver: "ZKTeco driver missing", usb_st_noreader: "no reader plugged in",
    usb_g_absent_title: "To enroll with a USB fingerprint reader plugged into this PC",
    usb_g_buy: "Reader to use: a <b>ZKTeco</b> USB fingerprint reader supported by the ZKFinger SDK 10 driver, for example the <b>SLK20R</b> (tested), the Live20R or the ZK9500. Windows Hello readers and readers of other brands do not work.",
    usb_starting: "starting zkenroll-agent…",
    usb_g_running: "Already installed on this PC: start it", usb_g_start: "Start zkenroll-agent",
    usb_g_running_hint: "The browser asks <b>“Open zkenroll-agent?”</b>: tick <b>Always allow</b>, then click <b>Open</b>. This window finds the agent within a few seconds.",
    usb_g_install: "First time on this PC: install it (once, about one minute)",
    usb_g_i1: "Download zkenroll-agent.exe", usb_g_i1b: "(from the pyzkaccess releases on GitHub).",
    usb_g_i2: "Open the downloaded file. Windows shows <b>“Windows protected your PC”</b>: click <b>More info</b>, then <b>Run anyway</b> (the program is not signed by a paid certificate).",
    usb_g_i3: "The agent asks <b>“Install zkenroll-agent on this PC?”</b>: click <b>Yes</b>. No administrator rights are needed.",
    usb_g_i4: "If it says the <b>ZKTeco driver</b> is missing, follow its explanations (download from ZKTeco, install, then unplug and plug the reader in again).",
    usb_g_i5: "Come back here: this window finds the agent by itself within a few seconds.",
    usb_g_lna: "The agent runs (fingerprint icon next to the clock) but is not found? If your browser asked to access <b>devices on your local network</b>, answer <b>Allow</b>. Otherwise click the icon left of the address bar > <b>Site settings</b> > <b>Local network access</b> > <b>Allow</b>, then reload the page.",
    usb_g_pair_title: "Last step: allow this page to use the reader of this PC",
    usb_g_pair_btn: "Allow this page",
    usb_g_p1: "Click <b>Allow this page</b> below.",
    usb_g_p2: "Your browser asks <b>“Open zkenroll-agent?”</b>: tick <b>Always allow</b> and click <b>Open</b>.",
    usb_g_p3: "The agent opens a window <b>“A Home Assistant page asks to use your fingerprint reader”</b> showing <span class=\"mono\">{o}</span>: it must be exactly the address of this page. Click <b>Yes</b>.",
    usb_g_p4: "This window updates by itself.",
    usb_g_old_title: "This PC has zkenroll-agent {v}: version {min} or later is needed.",
    usb_g_old: "Download the new version and open it: it replaces the old one (same steps as the first installation).",
    usb_g_driver_title: "The ZKTeco fingerprint driver is not installed on this PC.",
    usb_g_d1: "Open the ZKTeco page and download <b>ZKFinger SDK for Windows</b> (a free ZKTeco account may be asked).",
    usb_g_d1btn: "ZKTeco download page",
    usb_g_d2: "Open the .rar archive (Windows 11 opens it, otherwise 7-Zip) and run its setup program.",
    usb_g_d3: "Windows asks <b>“Do you want to allow this app to make changes to your device?”</b>: click <b>Yes</b>.",
    usb_g_d4: "Unplug the reader and plug it in again. This window updates by itself.",
    usb_g_noreader_t: "No USB fingerprint reader found on this PC",
    usb_g_noreader: "Plug the USB fingerprint reader into this PC. If it is plugged in, unplug it and plug it in again (and close ZKAccess if it is open).",
    usb_not_ready: "The USB reader of this PC is not ready yet: follow the steps shown.",
    usb_place: "Place the finger on the USB reader ({n}/3)", usb_again: "Place the same finger again ({n}/3)",
    usb_lift: "Lift the finger", usb_other: "That was another finger: lift it, then place the same finger again",
    usb_saving: "Saving the fingerprint…", usb_busy: "The USB reader is already enrolling a finger.",
    usb_err_reader_busy: "The USB reader is used by another program (ZKAccess?). Close it and try again.",
    usb_err_no_reader: "No USB fingerprint reader plugged into this PC.", usb_err_sdk: "ZKTeco fingerprint driver missing or not working on this PC.",
    usb_err_timeout: "No finger on the USB reader. Try again.", usb_err_merge: "The 3 presses did not match well enough. Try again.",
    usb_err_lost: "Lost contact with zkenroll-agent.", usb_err_import: "The fingerprint could not be saved: {e}", usb_cancelled: "Enrollment cancelled.", usb_retry: "Try again",
    formats: "Formats", format_v: "ZKFinger V{v}", on_readers: "On the readers",
    delete_format: "Delete the V{v} template only",
    to_assign_title: "To assign", to_assign_help: "Found on a reader without a request from Home Assistant (enrolled or typed on the reader's own menu). Already removed from the readers: assign each one to a person, or delete it.",
    nothing_to_assign: "Nothing to assign.",
    kind_finger: "Fingerprint", kind_card: "Card", kind_code: "Keypad code", found_on: "Found on {r} · UserID {u} · {t}",
    assign_to: "Assign to…", assign_item: "Assign: {k}", which_finger: "Which finger is it?",
    devices_title: "Readers", device_state: "State", algorithm: "Fingerprints", no_fp: "none",
    align: "Align on Home Assistant", align_title: "Align {r}",
    align_help: "The reader is rewritten to hold exactly what Home Assistant holds. What it holds that Home Assistant does not know (fingers, cards, codes) is put “to assign” first, nothing is lost.",
    aligned_ok: "Reader aligned ({w} writes, {q} item(s) to assign).",
    gaps: "Differences: {g}", divergence: "Why: {d}", offline: "Offline", last_check: "Last check {t}",
    device_settings: "Reader settings", install_settings: "Installation settings",
    install_help: "These settings apply to every reader. People, fingerprints, cards and codes are kept by Home Assistant and written to every reader.",
    notify_assign: "Notify when something is added on a reader without a request",
    numbering_locked: "The numbering can only be changed while there is nobody.",
    enrolled_on: "Enrolled on", source_unknown: "unknown", source_usb: "USB reader of a PC",
    finger_to_specify: "Finger to specify", ref_backups: "The people and fingerprints are kept by Home Assistant (included in its backups). The device backups below are copies of one reader.",
  },
  fr: {
    title: "Contrôle d'accès", device: "Appareil", connected: "Connecté", disconnected: "Déconnecté",
    tab_people: "Personnes", tab_activity: "Journal", tab_door: "Porte", tab_settings: "Réglages",
    people: "personnes", fingerprints: "empreintes", cards: "cartes", search: "Rechercher un nom ou un numéro",
    learn_card: "Apprendre une carte", new_person: "+ Nouvelle personne", person: "Personne", person_no: "Personne n° {n}",
    categories_col: "Catégories (empreintes)", card: "Carte", code: "Code", last_access: "Dernier passage",
    access: "Accès", active: "Actif", disabled: "Désactivé", yes: "Oui", none: "—", never: "Jamais",
    unassigned: "Non rattachés",
    unassigned_help: "UserID présents dans le lecteur qui ne suivent pas la numérotation « personne + catégorie » (ex. créés au clavier).",
    assign: "Rattacher à une personne…", delete: "Supprimer", cancel: "Annuler", save: "Enregistrer", done: "Terminer", close: "Fermer",
    back: "← Personnes", access_enabled: "Accès actif", admin: "Admin", admin_of: "Administrateur ({r})", admin_help: "Peut ouvrir le menu de ces lecteurs avec n'importe lequel de ses doigts, cartes ou codes", fingerprints_title: "Empreintes",
    fingers_help: "Chaque doigt enregistré appartient à une catégorie. Cliquez sur un doigt libre pour l'enregistrer, ou sur un doigt enregistré pour changer sa catégorie, remplacer son empreinte ou le supprimer.",
    replace_fingerprint: "Remplacer l'empreinte",
    replace_help: "L'empreinte actuelle reste valable jusqu'à l'enregistrement de la nouvelle.",
    replace_help_reader: "Un lecteur refuse un doigt qu'il connaît déjà : l'empreinte actuelle est d'abord retirée de ce lecteur, puis remise si l'enregistrement ne va pas au bout.",
    replace_preparing: "Retrait de l'empreinte actuelle du lecteur… Attendez avant d'ouvrir son menu.",
    replace_menu: "Cette empreinte ouvre le menu du terminal et en est retirée pendant l'opération. Pour ouvrir le menu, utilisez à la place : {l}.",
    menu_card: "carte", menu_code: "code clavier",
    replace_restored: "L'ancienne empreinte est en cours de remise sur le lecteur.",
    replace_formats: "Seul le format du lecteur choisi est remplacé : l'empreinte dans un autre format (ZKFinger V10 / V13) reste telle quelle.",
    left_hand: "Main gauche", right_hand: "Main droite",
    finger_little: "Auriculaire", finger_ring: "Annulaire", finger_middle: "Majeur", finger_index: "Index", finger_thumb: "Pouce",
    left: "gauche", right: "droit", finger_full: "{finger} {side}", category: "Catégorie", delete_fingerprint: "Supprimer l'empreinte",
    unplaced: "Empreintes non placées sur la main",
    unplaced_help: "Enregistrées au clavier : indiquez de quel doigt il s'agit pour l'afficher sur la main.",
    place_on: "Doigt", slot: "UserID {u} · emplacement {s}",
    categories_of: "Catégories", user_id: "UserID", relay: "Le lecteur ouvre sa gâche", relay_yes: "Oui", relay_no: "Non (Home Assistant seulement)",
    relay_help: "« Le lecteur ouvre sa gâche » : le lecteur actionne lui-même la gâche câblée sur lui (événement « granted »). Décoché, il refuse volontairement et seul Home Assistant réagit (événement « action »). Les automations fonctionnent dans les deux cas : réagir aux deux.",
    creds_title: "Cartes et codes clavier",
    creds_help: "Jusqu'à {n} cartes et un code par catégorie. Au clavier, le code se tape après le UserID : le même code peut servir dans toutes les catégories.",
    creds_help_extra: "Le lecteur ne garde qu'une carte par UserID : la carte 2 est enregistrée sur le UserID 9000 + celui de la catégorie (ex. 9100 pour 100), avec les mêmes droits.",
    card_n: "Carte {n}", card_slot: "Emplacement", first_free: "Premier emplacement libre", card_on_uid: "UserID {u}",
    replace: "Remplacer", remove: "Retirer", set_code: "Définir un code", change: "Changer", code_set: "Défini (••••)",
    identity: "Identité", name: "Nom (enregistré dans le lecteur)", person_number: "Numéro de personne",
    ha_person: "Personne Home Assistant", no_ha_person: "— aucune —",
    recent: "Derniers passages", delete_person: "Supprimer la personne",
    delete_person_help: "Supprime aussi les UserID {ids}, leurs empreintes, cartes, codes et droits. Une sauvegarde est faite avant.",
    delete_person_btn: "Supprimer {name}…",
    confirm_delete_person: "Supprimer {name} et tous ses identifiants ?",
    add_fingerprint: "Ajouter une empreinte", category_of_finger: "Catégorie de ce doigt",
    no_relay_note: "Avec « {c} », le lecteur n'ouvre pas sa propre gâche : seul Home Assistant réagit.",
    on_keypad: "Sur le clavier du lecteur, tapez :", admin_code: "code admin", add: "doigt de secours",
    place_finger: "posez le doigt <b>3 fois</b>", eq_person_cat: "= personne <b>{p}</b> + catégorie <b>{d} ({c})</b>",
    start: "Commencer", waiting: "En attente de la nouvelle empreinte sur le lecteur…", enrolled: "Empreinte enregistrée.",
    timeout: "Aucune nouvelle empreinte après 5 minutes. Réessayez.",
    push_on_terminal: "Sur le terminal :", push_menu: "Menu (M/OK)", push_users: "Utilisateurs", push_new: "Nouveau",
    push_user_id: "ID utilisateur", push_finger: "Empreinte", push_any_finger: "n'importe quel doigt",
    push_back: "puis revenez à l'écran d'accueil (touche Retour) pour enregistrer",
    push_note: "Dès que l'empreinte est enregistrée sur le terminal, Home Assistant la déplace sur <b>{f}</b> de {who} et supprime l'UserID {t}.",
    push_moving: "Empreinte vue sur l'UserID {t} : déplacement en cours…", enroll_error: "L'empreinte n'a pas pu être déplacée : {e}",
    card_wait: "Passez la carte devant le lecteur…", card_detected: "Carte détectée", unknown_to_device: "Inconnue du lecteur",
    enter_card: "…ou tapez le numéro de la carte", card_missing: "Passez une carte sur le lecteur ou tapez son numéro.", write_device: "Écrire dans le lecteur",
    code_title: "Code clavier — {c}", code_label: "Code (1 à 6 chiffres)",
    new_person_title: "Nouvelle personne", number_auto: "Numéro (vide = premier libre)",
    assign_title: "Rattacher le UserID {u}", existing_person: "Personne existante", new_number: "Nouveau numéro de personne",
    fs_title: "Empreintes non reconnues, 7 derniers jours", fs_since: "Empreintes non reconnues, depuis le {t}",
    fs_detail: "{f} essais sur {n}", fs_none: "Aucun doigt présenté", fs_unattributed: "{n} non attribués",
    fs_help: "Un lecteur ne dit pas à qui est le doigt qu'il n'a pas reconnu. Un échec est attribué à la personne qui entre par la même porte dans les 15 secondes suivantes ; son nom est alors affiché avec un point d'interrogation.",
    probable: "({p} ?)",
    filter_all: "Tout", filter_open: "Ouvertures", filter_actions: "Actions", filter_denied: "Refus",
    everyone: "Tout le monde", all_readers: "Tous les lecteurs", reader: "Lecteur", live: "En direct", assign_card: "Attribuer la carte…",
    res_granted: "Ouvert", res_action: "Action", res_denied: "Refusé", res_other: "Lecteur",
    method_fingerprint: "empreinte", method_card: "carte", method_code: "code clavier", method_remote: "à distance", method_other: "autre",
    second_presentation: "second passage", unknown_card: "Carte inconnue", unknown_user: "UserID {u}",
    door_n: "Porte {n} — relais de la gâche", door_sensor: "Capteur de porte", relay_state: "Relais", alarm: "Alarme",
    not_wired: "Non câblé", open_state: "Ouverte", closed_state: "Fermée", alarm_none: "Aucune", alarm_on: "Alarme",
    open_for: "Durée d'ouverture", open_door: "Ouvrir la porte", hold_open: "Maintenir ouverte", close_door: "Refermer",
    remote_note: "Les ouvertures à distance apparaissent au journal. Les automations peuvent utiliser le bouton « Ouvrir la porte » et l'action zkaccess_native.open_door.",
    door_settings: "Réglages de la porte", written_device: "(écrits dans le lecteur)",
    relay_seconds: "Durée d'activation du relais (s)", sensor_type: "Capteur de porte", sensor_0: "Aucun", sensor_1: "Normalement ouvert", sensor_2: "Normalement fermé",
    alarm_delay: "Alarme si porte restée ouverte (s)", verify_mode: "Mode de vérification (valeur du lecteur)",
    free_passage: "Plage d'ouverture libre (0 = aucune)", close_and_lock: "Reverrouiller dès la fermeture",
    save_device: "Enregistrer dans le lecteur", clock: "Horloge du lecteur", sync_now: "Remettre à l'heure", device_info: "Appareil",
    model: "Type de machine", firmware: "Firmware", doors: "Portes", cancel_alarm: "Annuler l'alarme",
    cancel_alarm_help: "Arrête l'alarme du lecteur (arrachement, porte forcée…).",
    action_categories: "Catégories d'action",
    categories_help: "UserID = numéro de personne (2 chiffres) + chiffre de catégorie. Ex. personne 12 + catégorie 3 = UserID 123. Les automations réagissent à « category » dans l'événement d'accès.",
    second_help: "Second passage : l'action de la catégorie part tout de suite ; présenter à nouveau la même carte ou le même doigt dans le délai lance aussi la seconde catégorie (gesture : double).",
    digit: "Chiffre", type: "Type", display_name: "Nom affiché", second_pres: "Second passage", used_by: "Utilisée par",
    unused: "— non utilisé —", type_open: "Ouvrir", type_close: "Fermer", type_lock: "Verrouiller", type_unlock: "Déverrouiller",
    type_arm: "Armer", type_disarm: "Désarmer", type_custom: "Personnalisé", fixed: "(fixe)", within: "Délai (s)",
    numbering: "Numérotation", numbering_category: "Personne + catégorie (UserID = personne × 10 + catégorie)",
    numbering_plain: "Un UserID par personne (sans catégories)",
    backups: "Sauvegardes",
    backups_help: "Personnes, empreintes, cartes, droits et plages horaires. Contient des données biométriques : stockées dans le dossier de configuration de Home Assistant et incluses dans ses sauvegardes.",
    on_change: "À chaque changement", nightly: "Chaque nuit", keep: "Conserver", backup_now: "Sauvegarder maintenant",
    download: "Télécharger", restore: "Restaurer…", import_file: "Importer un fichier…",
    restore_title: "Restaurer {name}", merge: "Fusionner (ajoute et met à jour)", replace_all: "Remplacer (copie exacte)",
    restore_help: "Une sauvegarde de l'état actuel est faite avant.",
    general: "Général", notify_keypad: "Notifier quand un utilisateur est ajouté au clavier",
    sync_readers: "Synchroniser les autres lecteurs (utilisateurs, cartes, codes, droits ; empreintes seulement vers les lecteurs de même algorithme)",
    sync_with: "Synchronisé avec", sync_no_fp: "sans empreintes", sync_numbering_warn: "Un lecteur utilise un schéma de numérotation différent et ne peut pas être synchronisé.",
    autosave: "Les modifications sont enregistrées immédiatement.",
    maintenance: "Maintenance", nightly_restart: "Redémarrer le lecteur chaque nuit à 4 h (après la mise à l'heure et la sauvegarde)",
    slow_restart: "Redémarrer le lecteur s'il répond lentement (plus de 0,5 s, mesuré chaque heure ; au plus toutes les 6 h)",
    rt_history: "Historique du temps de réponse", rt_24h: "24 h", rt_7d: "7 jours", rt_30d: "30 jours", rt_1y: "1 an",
    rt_threshold: "seuil de redémarrage {s} s", rt_no_data: "Aucune mesure sur cette période pour l'instant.", rt_loading: "Chargement…",
    rt_no_recorder: "L'historique nécessite l'intégration Recorder (et le capteur de temps de réponse activé).",
    rt_summary: "{n} mesures · médiane {m} s · max {x} s", rt_summary_stats: "moyenne {m} s · max {x} s",
    rt_band: "trait : moyenne horaire · bande : min–max", rt_band_day: "trait : moyenne journalière · bande : min–max",
    rt_restart: "Lecteur redémarré ({r})", rt_restarts: "pointillés : redémarrages du lecteur",
    response_time: "Temps de réponse", not_measured: "pas encore mesuré", measure_now: "Mesurer maintenant", restart_device: "Redémarrer le lecteur",
    restart_confirm: "Redémarrer le lecteur maintenant ? Il est indisponible environ 25 secondes (aucun accès pendant ce temps) ; données et gâche ne sont pas touchées.",
    restart_sent: "Redémarrage envoyé : retour dans environ 25 s", response_measured: "Temps de réponse : {s} s",
    last_restart: "dernier redémarrage {t} ({r})", restart_nightly: "nuit", restart_slow: "lecteur lent", restart_button: "bouton",
    restart_service: "action", restart_panel: "panneau",
    panel_title: "Nom dans le menu latéral (vide = par défaut)", poll_interval: "Intervalle d'interrogation du lecteur (s)", poll_help: "Fréquence de lecture du journal temps réel du lecteur : plus court réagit plus vite, plus long sollicite moins le lecteur (0,3 à 3 s).",
    saved: "Enregistré", error: "Erreur", loading: "Chargement…", no_device: "Aucun appareil ZKAccess n'est configuré.",
    reason_change: "Changement détecté", reason_nightly: "Nocturne", reason_manual: "Manuelle",
    phones: "Téléphones", phones_help: "Un téléphone qui scanne un des tags NFC déclarés dans les réglages agit comme un badge de la catégorie choisie.",
    pair_phone: "Associer un téléphone", no_phone: "Aucun téléphone", pair_title: "Associer un téléphone",
    pair_wait: "Scannez un des tags NFC déclarés avec le téléphone à associer (2 minutes)…", paired: "Téléphone associé : {n}",
    pair_timeout: "Aucun tag scanné en 2 minutes.", pair_no_tag: "Déclarez d'abord un tag NFC dans les réglages.",
    method_phone: "téléphone", enabled_lbl: "Actif",
    tags: "Tags NFC (téléphones)", tags_help: "Tags Home Assistant qui servent de lecteurs : un téléphone associé qui en scanne un est contrôlé comme un badge. Créez les tags dans Paramètres → Tags.",
    no_tags: "Aucun tag dans Home Assistant (Paramètres → Tags).", door_lbl: "Porte",
    type_toggle: "Bascule (selon un état)", toggle_entity: "Entité", toggle_on: "Si active →", toggle_off: "Si inactive →",
    toggle_help: "Bascule : un seul passage, Home Assistant choisit la catégorie selon l'état d'une entité (active = on, verrouillé, armé…).",
    clock_offset: "Écart avant la dernière remise à l'heure : {s} s",
    on_hand: "Doigt sur la main", not_placed: "— non placé —", nfc_tag: "Tag NFC « {n} »", reload: "Relire le lecteur",
    confirm: "Confirmer",
    cat_active: "Active", cat_active_help: "Désactiver une catégorie pour cette personne : le lecteur refuse ses doigts, sa carte et son code, et Home Assistant les traite comme refusés.",
    identify: "Identifier un doigt", identify_title: "Identifier un doigt",
    identify_existing: "Déjà enregistré ? L'identifier sur le lecteur",
    identify_note: "Pendant l'identification, le lecteur sert seulement à reconnaître le doigt : ses accès ne déclenchent aucune automation et ne sont pas journalisés (arrêt après 60 s sans doigt). Le lecteur peut toutefois actionner sa propre sortie de gâche.",
    identify_wait: "Posez le doigt sur le lecteur…",
    identify_unknown: "Le lecteur ne connaît pas ce doigt. Essayez un autre doigt, ou enregistrez-le.",
    identify_isolating: "Le UserID {u} a plusieurs empreintes : séparation sur le lecteur…",
    identify_again: "Reposez le même doigt sur le lecteur.",
    identify_notyet: "Pas encore reconnu (le lecteur peut mettre jusqu'à 45 s environ) : reposez le même doigt.",
    identify_other: "Ce n'est pas le même doigt : reposez le doigt de la première étape.",
    identify_restoring: "Remise en place des empreintes…",
    identify_found: "Empreinte trouvée", identify_found_of: "{name} · UserID {u} · emplacement {s}",
    identify_wrong_person: "Ce doigt appartient à {name} ({finger}). Identification arrêtée.", identify_wrong_person_any: "Ce doigt appartient à {name}. Identification arrêtée.", identify_current: "Doigt actuel : <b style=\"font-weight:500\">{finger}</b>", finger_unassigned: "non attribué", identify_category: "Catégorie : <b style=\"font-weight:500\">{c}</b>",
    identify_next: "Identifier un autre doigt", identify_timeout: "Aucun doigt en 60 s.", identify_cancelled: "Identification annulée.",
    identify_error: "Échec de l'identification : {e}",
    tab_assign: "À affecter", tab_devices: "Appareils",
    st_ok: "À jour", st_pending: "En cours d'écriture", st_isolated: "Lecteur isolé", st_new: "Lecteur pas encore aligné",
    st_missing_format: "Pas enregistrée dans le format de ce lecteur", st_none: "Lecteur sans empreintes",
    alert_isolated: "{n} lecteur(s) isolé(s) : rien ne leur est écrit tant qu'ils ne sont pas alignés sur Home Assistant (onglet Appareils).",
    alert_missing: "{n} doigt(s) ne sont pas connus dans tous les formats (ZKFinger V10 / V13) : enregistrez-les une fois sur un lecteur du format manquant.",
    alert_assign: "{n} élément(s) ajouté(s) sur un lecteur sans demande de Home Assistant : affectez-les ou supprimez-les.",
    alert_unplaced: "{n} doigt(s) à préciser : indiquez de quel doigt il s'agit.",
    see: "Voir", online: "En ligne",
    act_sync: "Synchronisation", act_enrollment: "Enregistrement",
    act_identification: "Identification", act_journal: "Remise en place",
    reader_for_enroll: "Lecteur sur lequel enregistrer", reader_for_identify: "Lecteur sur lequel poser le doigt", reader_unavailable: "indisponible ({r})",
    enroll_spread: "Empreinte enregistrée dans Home Assistant : envoi aux lecteurs…",
    enroll_spread_done: "Empreinte présente sur tous les lecteurs de son format.",
    enroll_preparing: "Préparation du lecteur (création de l'UserID {u})… Vous pouvez déjà taper * #, le code admin et 3 ; tapez l'UserID quand ce message a disparu.",
    enroll_prep_error: "Le lecteur n'a pas pu être préparé : {e}",
    keypad_note: "Le lecteur demande le doigt 3 fois. Home Assistant récupère ensuite la nouvelle empreinte tout seul et l'envoie aux autres lecteurs.",
    usb_reader: "Lecteur USB de ce PC", usb_ready: "ZKFinger V10 · prêt", usb_checking: "recherche de zkenroll-agent…",
    usb_st_absent: "pas encore installé sur ce PC", usb_st_unpaired: "cette page n'est pas encore autorisée", usb_st_old: "agent à mettre à jour",
    usb_st_driver: "pilote ZKTeco absent", usb_st_noreader: "aucun lecteur branché",
    usb_g_absent_title: "Pour enregistrer avec un lecteur d'empreintes USB branché sur ce PC",
    usb_g_buy: "Lecteur à utiliser : un lecteur d'empreintes USB <b>ZKTeco</b> pris en charge par le pilote ZKFinger SDK 10, par exemple le <b>SLK20R</b> (testé), le Live20R ou le ZK9500. Les lecteurs Windows Hello et ceux d'autres marques ne fonctionnent pas.",
    usb_starting: "démarrage de zkenroll-agent…",
    usb_g_running: "Déjà installé sur ce PC : démarrez-le", usb_g_start: "Démarrer zkenroll-agent",
    usb_g_running_hint: "Le navigateur demande <b>« Ouvrir zkenroll-agent ? »</b> : cochez <b>Toujours autoriser</b>, puis cliquez sur <b>Ouvrir</b>. Cette fenêtre trouve l'agent en quelques secondes.",
    usb_g_install: "Première fois sur ce PC : installez-le (une seule fois, environ une minute)",
    usb_g_i1: "Télécharger zkenroll-agent.exe", usb_g_i1b: "(depuis les versions publiées de pyzkaccess sur GitHub).",
    usb_g_i2: "Ouvrez le fichier téléchargé. Windows affiche <b>« Windows a protégé votre ordinateur »</b> : cliquez sur <b>Informations complémentaires</b>, puis sur <b>Exécuter quand même</b> (le programme n'est pas signé par un certificat payant).",
    usb_g_i3: "L'agent demande <b>« Installer zkenroll-agent sur ce PC ? »</b> : cliquez sur <b>Oui</b>. Aucun droit administrateur n'est demandé.",
    usb_g_i4: "S'il indique que le <b>pilote ZKTeco</b> manque, suivez ses explications (téléchargement chez ZKTeco, installation, puis débrancher et rebrancher le lecteur).",
    usb_g_i5: "Revenez ici : cette fenêtre trouve l'agent toute seule en quelques secondes.",
    usb_g_lna: "L'agent tourne (icône d'empreinte près de l'horloge) mais n'est pas trouvé ? Si votre navigateur a demandé d'accéder aux <b>appareils de votre réseau local</b>, répondez <b>Autoriser</b>. Sinon cliquez sur l'icône à gauche de l'adresse > <b>Paramètres du site</b> > <b>Accès au réseau local</b> > <b>Autoriser</b>, puis rechargez la page.",
    usb_g_pair_title: "Dernière étape : autoriser cette page à utiliser le lecteur de ce PC",
    usb_g_pair_btn: "Autoriser cette page",
    usb_g_p1: "Cliquez sur <b>Autoriser cette page</b> ci-dessous.",
    usb_g_p2: "Le navigateur demande <b>« Ouvrir zkenroll-agent ? »</b> : cochez <b>Toujours autoriser</b> puis cliquez sur <b>Ouvrir</b>.",
    usb_g_p3: "L'agent ouvre une fenêtre <b>« Une page Home Assistant demande à utiliser votre lecteur d'empreintes »</b> avec l'adresse <span class=\"mono\">{o}</span> : ce doit être exactement l'adresse de cette page. Cliquez sur <b>Oui</b>.",
    usb_g_p4: "Cette fenêtre se met à jour toute seule.",
    usb_g_old_title: "Ce PC a zkenroll-agent {v} : la version {min} ou plus récente est nécessaire.",
    usb_g_old: "Téléchargez la nouvelle version et ouvrez-la : elle remplace l'ancienne (mêmes étapes que la première installation).",
    usb_g_driver_title: "Le pilote d'empreintes ZKTeco n'est pas installé sur ce PC.",
    usb_g_d1: "Ouvrez la page ZKTeco et téléchargez <b>ZKFinger SDK for Windows</b> (un compte ZKTeco gratuit peut être demandé).",
    usb_g_d1btn: "Page de téléchargement ZKTeco",
    usb_g_d2: "Ouvrez l'archive .rar (Windows 11 sait l'ouvrir, sinon 7-Zip) et lancez son programme d'installation.",
    usb_g_d3: "Windows demande <b>« Voulez-vous autoriser cette application à apporter des modifications à votre appareil ? »</b> : cliquez sur <b>Oui</b>.",
    usb_g_d4: "Débranchez le lecteur puis rebranchez-le. Cette fenêtre se met à jour toute seule.",
    usb_g_noreader_t: "Aucun lecteur d'empreintes USB trouvé sur ce PC",
    usb_g_noreader: "Branchez le lecteur d'empreintes USB sur ce PC. S'il est branché, débranchez-le puis rebranchez-le (et fermez ZKAccess s'il est ouvert).",
    usb_not_ready: "Le lecteur USB de ce PC n'est pas encore prêt : suivez les étapes affichées.",
    usb_place: "Posez le doigt sur le lecteur USB ({n}/3)", usb_again: "Reposez le même doigt ({n}/3)",
    usb_lift: "Levez le doigt", usb_other: "Ce n'était pas le même doigt : levez-le, puis reposez le même doigt",
    usb_saving: "Enregistrement de l'empreinte…", usb_busy: "Le lecteur USB est déjà en train d'enregistrer un doigt.",
    usb_err_reader_busy: "Le lecteur USB est utilisé par un autre programme (ZKAccess ?). Fermez-le et réessayez.",
    usb_err_no_reader: "Aucun lecteur d'empreinte USB branché sur ce PC.", usb_err_sdk: "Pilote d'empreinte ZKTeco absent ou en panne sur ce PC.",
    usb_err_timeout: "Aucun doigt sur le lecteur USB. Réessayez.", usb_err_merge: "Les 3 appuis ne concordent pas assez. Réessayez.",
    usb_err_lost: "Contact perdu avec zkenroll-agent.", usb_err_import: "L'empreinte n'a pas pu être enregistrée : {e}", usb_cancelled: "Enregistrement annulé.", usb_retry: "Réessayer",
    formats: "Formats", format_v: "ZKFinger V{v}", on_readers: "Sur les lecteurs",
    delete_format: "Supprimer seulement le modèle V{v}",
    to_assign_title: "À affecter", to_assign_help: "Trouvés sur un lecteur sans demande de Home Assistant (enregistrés ou tapés dans le menu du lecteur). Déjà retirés des lecteurs : affectez chacun à une personne, ou supprimez-le.",
    nothing_to_assign: "Rien à affecter.",
    kind_finger: "Empreinte", kind_card: "Carte", kind_code: "Code clavier", found_on: "Trouvé sur {r} · UserID {u} · {t}",
    assign_to: "Affecter à…", assign_item: "Affecter : {k}", which_finger: "De quel doigt s'agit-il ?",
    devices_title: "Lecteurs", device_state: "État", algorithm: "Empreintes", no_fp: "aucune",
    align: "Aligner sur Home Assistant", align_title: "Aligner {r}",
    align_help: "Le lecteur est réécrit pour contenir exactement ce que contient Home Assistant. Ce qu'il contient et que Home Assistant ne connaît pas (doigts, cartes, codes) est d'abord mis « à affecter » : rien n'est perdu.",
    aligned_ok: "Lecteur aligné ({w} écritures, {q} élément(s) à affecter).",
    gaps: "Écarts : {g}", divergence: "Raison : {d}", offline: "Hors ligne", last_check: "Dernière vérification {t}",
    device_settings: "Réglages du lecteur", install_settings: "Réglages de l'installation",
    install_help: "Ces réglages s'appliquent à tous les lecteurs. Les personnes, empreintes, cartes et codes sont tenus par Home Assistant et écrits dans tous les lecteurs.",
    notify_assign: "Notifier quand quelque chose est ajouté sur un lecteur sans demande",
    numbering_locked: "La numérotation ne peut être changée que lorsqu'il n'y a personne.",
    enrolled_on: "Enregistrée sur", source_unknown: "inconnu", source_usb: "Lecteur USB d'un PC",
    finger_to_specify: "Doigt à préciser", ref_backups: "Les personnes et empreintes sont tenues par Home Assistant (incluses dans ses sauvegardes). Les sauvegardes ci-dessous sont des copies d'un lecteur.",
  },
};

// Date/time options following the user's Home Assistant profile: 12/24 h (time_format
// "language" / "system" / "12" / "24", same rule as the HA frontend) and time zone ("server" =
// the HA server's zone, "local" = the browser's).
const haTimeOpts = (hass) => {
  const loc = hass?.locale || {};
  const lang = loc.language || hass?.language || undefined;
  let hour12;
  if (loc.time_format === "12" || loc.time_format === "24") hour12 = loc.time_format === "12";
  else hour12 = new Date(2023, 0, 1, 22).toLocaleString(loc.time_format === "system" ? undefined : lang).includes("10");
  const opts = { hour12 };
  if (loc.time_zone === "server" && hass?.config?.time_zone) opts.timeZone = hass.config.time_zone;
  return [lang, opts];
};
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const STYLE = `
:host { display: block; min-height: 100vh; background: var(--primary-background-color, #f4f6f8);
  color: var(--primary-text-color, #1f2933); font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
  --zk-accent: #0f766e; --zk-muted: var(--secondary-text-color, #52606d); --zk-line: var(--divider-color, #e3e8ee);
  --zk-card: var(--card-background-color, #fff); }
* { box-sizing: border-box; }
header { position: sticky; background: var(--app-header-background-color, var(--zk-card)); color: var(--app-header-text-color, inherit);
  border-bottom: 1px solid var(--zk-line); position: sticky; top: 0; z-index: 2; }
.bar { max-width: 1200px; margin: 0 auto; padding: 10px 16px 0; display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.bar h1 { margin: 0; font-size: 20px; font-weight: 500; }
nav { max-width: 1200px; margin: 0 auto; padding: 0 16px; display: flex; flex-wrap: wrap; gap: 24px; }
.tab { font: inherit; font-weight: 500; background: none; border: none; border-bottom: 3px solid transparent;
  padding: 12px 2px; color: inherit; opacity: .75; min-height: 44px; cursor: pointer; }
.tab.on { opacity: 1; border-bottom-color: var(--zk-accent); color: var(--zk-accent); }
main { max-width: 1200px; margin: 0 auto; padding: 20px 16px 48px; display: flex; flex-direction: column; gap: 18px; }
.card { background: var(--zk-card); border: 1px solid var(--zk-line); border-radius: 12px; padding: 18px; }
.card h2 { margin: 0 0 10px; font-size: 16px; font-weight: 500; }
.sub, .muted { font-size: 13px; color: var(--zk-muted); }
.sub { margin: 0 0 14px; }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.cols { display: flex; flex-wrap: wrap; gap: 18px; align-items: flex-start; }
.grow { flex: 999 1 560px; min-width: 0; display: flex; flex-direction: column; gap: 18px; }
.side { flex: 1 1 320px; min-width: 0; display: flex; flex-direction: column; gap: 18px; }
.btn { font: inherit; font-weight: 500; border-radius: 8px; padding: 8px 14px; min-height: 40px;
  border: 1px solid var(--zk-line); background: var(--zk-card); color: inherit; cursor: pointer; }
.btn.primary { background: var(--zk-accent); border-color: var(--zk-accent); color: #fff; }
.btn.danger { color: var(--error-color, #b42318); border-color: color-mix(in srgb, var(--error-color, #b42318) 40%, transparent); }
.btn:disabled { opacity: .5; cursor: default; }
.btn.sm { padding: 4px 10px; min-height: 34px; font-size: 13px; }
.cred { display: grid; grid-template-columns: 44px minmax(0, 1fr) auto; align-items: center; gap: 8px; }
.cred .val { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cred .btns { display: flex; gap: 6px; }
.btn.sm { padding: 4px 10px; min-height: 34px; font-size: 13px; }
.cred { display: grid; grid-template-columns: 44px 1fr auto; align-items: center; gap: 8px; }
.cred .btns { display: flex; gap: 6px; }
.pill { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 3px 10px; font-size: 12px; font-weight: 500; white-space: nowrap; }
.status { margin-left: auto; }
.rlist { display: grid; grid-template-columns: auto auto; gap: 2px 10px; border: 0; background: none; padding: 0; cursor: pointer; font: inherit; font-size: 12px; line-height: 1.4; text-align: left; color: inherit; }
.rlist b { font-weight: 500; }
input, select { font: inherit; font-size: 14px; color: inherit; background: var(--zk-card); padding: 8px 10px;
  border-radius: 8px; border: 1px solid var(--zk-line); min-height: 40px; }
label.field { display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: var(--zk-muted); }
label.field input, label.field select { color: var(--primary-text-color, #1f2933); }
label.chk { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; font-size: 14px; }
input[type=checkbox], input[type=radio] { width: 18px; height: 18px; min-height: 0; accent-color: var(--zk-accent); }
.tablewrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--zk-muted); font-weight: 500;
  text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--zk-line); }
td { padding: 10px 12px; border-bottom: 1px solid var(--zk-line); font-size: 14px; vertical-align: middle; }
tr.click { cursor: pointer; } tr.click:hover td { background: color-mix(in srgb, var(--zk-accent) 6%, transparent); }
.avatar { width: 36px; height: 36px; border-radius: 50%; color: #fff; display: inline-flex; align-items: center;
  justify-content: center; font-weight: 500; flex: none; }
.mono { font-family: ui-monospace, monospace; }
.warn { background: color-mix(in srgb, #f59e0b 12%, var(--zk-card)); border-color: color-mix(in srgb, #f59e0b 45%, transparent); }
.hands { container-type: inline-size; display: flex; flex-wrap: wrap; justify-content: center; align-items: stretch; gap: 24px 24px; }
.hand { display: flex; flex-direction: column; align-items: center; gap: 8px; }
.hand > b { margin-top: auto; }
.hand-sep { width: 3px; align-self: stretch; border-radius: 2px; background: var(--zk-line); }
@container (max-width: 760px) { .hand-sep { display: none; } }
.fingers { display: flex; align-items: flex-start; gap: 8px; }
.fcol { display: flex; flex-direction: column; align-items: center; gap: 5px; width: 64px; }
.ftip { height: 108px; display: flex; align-items: flex-end; }
.fcol .pill { white-space: normal; text-align: center; justify-content: center; line-height: 1.2; padding: 3px 7px; max-width: 100%; }
.finger { font: inherit; width: 52px; border-radius: 26px 26px 12px 12px; cursor: pointer; display: flex;
  flex-direction: column; align-items: center; justify-content: flex-start; gap: 3px; padding: 8px 0 4px; overflow: hidden; color: #fff; }
.finger svg { flex: none; }
.fsrc { margin-top: auto; max-width: 100%; box-sizing: border-box; padding: 1px 2px; border-radius: 5px; background: rgba(255, 255, 255, .92); color: #1f2933;
  font-size: 10px; font-weight: 500; line-height: 1.15; text-align: center; overflow: hidden; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.finger.free { background: transparent; border: 2px dashed var(--zk-muted); color: var(--zk-muted); font-size: 20px; }
.finger.sel { outline: 3px solid #f59e0b; outline-offset: 3px; }
tr.off td { color: var(--zk-muted); } tr.off td .pill { opacity: .45; }
.fname { font-size: 12px; color: var(--zk-muted); text-align: center; }
.detail { margin-top: 18px; border: 1px solid var(--zk-line); border-radius: 10px; padding: 14px; display: flex; flex-wrap: wrap; align-items: flex-end; gap: 14px; }
.list > div { padding: 10px 0; border-top: 1px solid var(--zk-line); }
.ev { display: flex; align-items: center; gap: 14px; padding: 12px 16px; border-bottom: 1px solid var(--zk-line); }
.ev .dot { width: 34px; height: 34px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-weight: 700; flex: none; }
.chip { font: inherit; font-size: 14px; border-radius: 999px; padding: 6px 14px; min-height: 36px; border: 1px solid var(--zk-line); background: var(--zk-card); color: inherit; cursor: pointer; }
.chip.on { background: var(--zk-accent); border-color: var(--zk-accent); color: #fff; }
.key { display: inline-flex; align-items: center; justify-content: center; min-width: 32px; height: 32px; padding: 0 8px;
  border-radius: 8px; border: 1px solid var(--zk-line); border-bottom-width: 3px; font-weight: 700; }
.key.big { min-width: 40px; height: 40px; font-size: 18px; color: var(--zk-accent); border-color: var(--zk-accent); }
.stat { display: flex; flex-direction: column; gap: 4px; padding: 12px; border-radius: 10px; background: color-mix(in srgb, var(--zk-line) 40%, transparent); flex: 1 1 130px; }
.stat b { font-size: 17px; font-weight: 500; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; }
.modal { position: fixed; inset: 0; background: rgba(15, 23, 42, .55); display: flex; align-items: flex-start; justify-content: center;
  padding: 48px 16px; z-index: 10; overflow-y: auto; }
.dlg { background: var(--zk-card); border-radius: 16px; padding: 22px; width: 100%; max-width: 560px; display: flex; flex-direction: column; gap: 16px;
  box-shadow: 0 20px 50px rgba(15, 23, 42, .3); }
.dlg h2 { margin: 0; font-size: 19px; font-weight: 500; }
.actions { display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap; }
.toast { position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%); background: #1f2933; color: #fff; padding: 10px 18px;
  border-radius: 8px; z-index: 20; font-size: 14px; max-width: 90vw; }
.toast.err { background: #b42318; }
.spin { width: 14px; height: 14px; border-radius: 50%; border: 2px solid var(--zk-accent); border-right-color: transparent;
  display: inline-block; animation: s 1s linear infinite; }
@keyframes s { to { transform: rotate(360deg); } }
.dots { display: inline-flex; gap: 3px; align-items: center; }
.dot-s { width: 9px; height: 9px; border-radius: 50%; display: inline-block; border: 1.5px solid transparent; }
.dot-s.ok { background: #12b76a; } .dot-s.pending { background: #f59e0b; } .dot-s.isolated, .dot-s.new { background: #98a2b3; }
.dot-s.missing_format { background: transparent; border-color: #f59e0b; } .dot-s.none { display: none; }
.alert { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-radius: 10px; font-size: 14px;
  background: color-mix(in srgb, #f59e0b 12%, var(--zk-card)); border: 1px solid color-mix(in srgb, #f59e0b 45%, transparent); }
.alert.grey { background: color-mix(in srgb, #98a2b3 14%, var(--zk-card)); border-color: color-mix(in srgb, #98a2b3 50%, transparent); }
.badge { background: #b42318; color: #fff; border-radius: 999px; font-size: 11px; padding: 1px 7px; margin-left: 4px; }
:host([busy]) header::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px;
  background: linear-gradient(90deg, transparent, var(--zk-accent), transparent); background-size: 50% 100%;
  background-repeat: no-repeat; animation: zkbar 1s linear infinite; }
:host([busy]) .btn, :host([busy]) select, :host([busy]) input[type=checkbox] { pointer-events: none; opacity: .6; }
@keyframes zkbar { from { background-position: -50% 0; } to { background-position: 150% 0; } }
@media (max-width: 600px) { .bar h1 { font-size: 18px; } .status { margin-left: 0; } }
`;

class ZkAccessPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._s = { view: "people", devices: [], entryId: null, state: null, ref: null, history: [], fingerStats: [], filter: "all",
      personFilter: "", readerFilter: "all", search: "", person: null, finger: null, modal: null, door: null, doorNo: 1, backups: [], loading: true };
    this._unsub = null;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._start();
    if (this._menu) this._menu.hass = hass;
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  disconnectedCallback() {
    if (this._unsub) { this._unsub.then((u) => u()).catch(() => {}); this._unsub = null; }
    if (this._unsubRef) { this._unsubRef.then((u) => u()).catch(() => {}); this._unsubRef = null; }
  }

  connectedCallback() {
    if (this._hass && !this._unsub && this._s.entryId) this._subscribe();
  }

  // ------------------------------------------------------------------ helpers
  t(key, vars) {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").split("-")[0];
    let s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }

  ws(type, data = {}) {
    return this._hass.connection.sendMessagePromise({ type: `${DOMAIN}/${type}`, entry_id: this._s.entryId, ...data });
  }

  /** Installation API (the reference, every reader): ref/* commands, no entry_id. */
  rws(type, data = {}) {
    return this._hass.connection.sendMessagePromise({ type: `${DOMAIN}/ref/${type}`, ...data });
  }

  async rcall(type, data, okMessage) {
    this.busy(1);
    try {
      const r = await this.rws(type, data);
      if (okMessage) this.toast(okMessage);
      return r;
    } catch (e) {
      this.toast(`${this.t("error")}: ${e.message || e.code || e}`, true);
      throw e;
    } finally {
      this.busy(-1);
    }
  }

  busy(delta) {
    this._busyCount = Math.max(0, (this._busyCount || 0) + delta);
    this.toggleAttribute("busy", this._busyCount > 0);
  }

  async call(type, data, okMessage) {
    this.busy(1);
    try {
      const r = await this.ws(type, data);
      if (okMessage) this.toast(okMessage);
      return r;
    } catch (e) {
      this.toast(`${this.t("error")}: ${e.message || e.code || e}`, true);
      throw e;
    } finally {
      this.busy(-1);
    }
  }

  toast(msg, err = false) {
    this._toast = { msg, err };
    this.render();
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => { this._toast = null; this.render(); }, 3500);
  }

  fmtTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    const [lang, o] = haTimeOpts(this._hass);
    return isNaN(d) ? iso : d.toLocaleString(lang,
      { ...o, weekday: "short", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
  }

  cats() { return this._s.ref?.settings?.categories || this._s.state?.categories || {}; }
  catName(d) { const c = this.cats()[String(d)]; return c ? c.name : `#${d}`; }
  color(d) { return PALETTE[Number(d) % PALETTE.length]; }
  plain() { return (this._s.ref?.settings?.numbering || this._s.state?.numbering) === "plain"; }
  /** People of the reference (the same on every reader). */
  persons() { return this._s.ref?.persons || []; }
  readers() { return this._s.ref?.readers || []; }
  /** Readers whose users can be administrators (PUSH terminals), offline ones included. */
  roleReaders() { return [...this.readers(), ...(this._s.ref?.not_loaded || [])].filter((r) => r.roles); }
  readerName(id) { return this.readers().find((r) => r.entry_id === id)?.name || id; }
  /** 0.7: every reader holds the same people, so every access event counts. */
  mine(h) { return true; }
  /** Phones are paired on one reader (its NFC tags): those of the device shown. */
  phonesOf(num) { return (this._s.state?.snapshot?.persons || []).find((p) => p.num === num)?.phones || []; }
  /** One dot per reader: the state of an item on each reader. */
  dots(status) {
    return `<span class="dots">${this.readers().map((r) => { const st = (status || {})[r.entry_id];
      return st ? `<span class="dot-s ${st}" title="${esc(r.name)} : ${esc(this.t("st_" + st))}"></span>` : ""; }).join("")}</span>`;
  }
  /** Worst state of a person's items, per reader. */
  personStatus(p) {
    const order = ["ok", "none", "missing_format", "pending", "new", "isolated"], out = {};
    const add = (status) => { for (const [eid, st] of Object.entries(status || {}))
      if (order.indexOf(st) > order.indexOf(out[eid] ?? "ok")) out[eid] = st; else out[eid] ??= st; };
    for (const c of p.categories) { add(c.status); add(c.code_status); for (const k of c.cards) add(k.status); }
    for (const f of p.fingers) add(f.status);
    return out;
  }
  /** Name shown for an access: the reader's name first when several readers are set up. */
  who(h, name) { return h.reader && this._s.devices.length > 1 ? `${h.reader} · ${name}` : name; }
  /** " (Alice ?)" after a refusal: the person let in just after it, "" when unknown. */
  probable(h) {
    if (!h.probable_person) return "";
    return " " + this.t("probable", { p: h.probable_name || this.t("person_no", { n: h.probable_person }) });
  }
  findPerson(num) { return this.persons().find((p) => p.num === num); }
  fingerName(i) {
    const name = this.t("finger_full", { finger: this.t("finger_" + FINGER_KEYS[i]).toLowerCase(), side: this.t(i < 5 ? "left" : "right") });
    return name.charAt(0).toUpperCase() + name.slice(1);
  }

  // ------------------------------------------------------------------ loading
  async _start() {
    try {
      this._s.devices = await this._hass.connection.sendMessagePromise({ type: `${DOMAIN}/devices` });
    } catch (e) { this._s.devices = []; }
    this._s.entryId = this._s.devices[0]?.entry_id || null;
    if (this._s.entryId) await this._loadDevice(); else { this._s.loading = false; this.render(); }
  }

  async _loadDevice() {
    this._s.loading = true; this.render();
    if (this._unsub) { this._unsub.then((u) => u()).catch(() => {}); this._unsub = null; }
    try {
      [this._s.ref, this._s.state] = await Promise.all([this.rws("state"), this.ws("state")]);
      // Every reader's history: the Activity tab shows one reader or all of them.
      await this.loadHistory();
    } catch (e) { this.toast(`${this.t("error")}: ${e.message || e}`, true); }
    this._s.loading = false;
    this._subscribe();
    this.render();
  }

  async loadHistory() {
    [this._s.history, this._s.fingerStats] = await Promise.all([
      this.ws("history", { limit: 500, entry_id: "all" }), this.ws("finger_stats", { entry_id: "all" })]);
  }

  _subscribe() {
    this._unsub = this._hass.connection.subscribeMessage((msg) => this._onPush(msg),
      { type: `${DOMAIN}/subscribe`, entry_id: "all" });
    if (!this._unsubRef) this._unsubRef = this._hass.connection.subscribeMessage(() => this._reloadRef(),
      { type: `${DOMAIN}/ref/subscribe` });
  }

  _reloadRef() {
    clearTimeout(this._refTimer);
    this._refTimer = setTimeout(async () => {
      try { this._s.ref = await this.rws("state"); this.render(); } catch (e) { /* offline */ }
    }, 300);
  }

  async _onPush(msg) {
    if (msg.kind === "event") {
      this._s.history.unshift(msg.event);
      this._s.history.length = Math.min(this._s.history.length, 500);
      const m = this._s.modal;
      if (m && m.kind === "card" && !m.card && msg.event.card && !msg.event.person) {
        m.card = msg.event.card; m.cardInput = String(msg.event.card);
      }
      this.render();
      // An accepted access tells who the refusals just before were for; the failure rate moves too.
      clearTimeout(this._historyTimer);
      this._historyTimer = setTimeout(async () => {
        try { await this.loadHistory(); this.render(); } catch (e) { /* offline */ }
      }, 300);
    } else if (msg.kind === "changed") {
      const m = this._s.modal;
      // Enrollment: on the reader it was started on (not necessarily the one shown).
      if (msg.enroll && m?.kind === "enroll" && msg.entry_id === m.entry) {
        if (msg.enroll.state === "waiting") m.preparing = false;      // UserID ready on the reader
        else {
          m.step = msg.enroll.state === "done" ? "spread" : msg.enroll.state === "error" ? "error" : "timeout";
          m.error = msg.enroll.error || null; m.preparing = false; m.prepError = msg.enroll.stage === "prepare";
          this._reloadRef();
        }
      }
      // Identification: on the reader it was started on (not necessarily the one shown).
      if (msg.identify && m?.kind === "identify" && msg.entry_id === m.entry) Object.assign(m, { id: msg.identify });
      if (msg.entry_id && msg.entry_id !== this._s.entryId) { this.render(); return; }   // another reader
      if (msg.pair && m?.kind === "pair") { m.step = msg.pair.state; m.name = msg.pair.name; }
      clearTimeout(this._reloadTimer);
      this._reloadTimer = setTimeout(async () => {
        try { this._s.state = await this.ws("state"); this.render(); } catch (e) { /* offline */ }
      }, 300);
    }
  }

  async refresh() {
    this.busy(1);
    try { [this._s.ref, this._s.state] = await Promise.all([this.rws("state"), this.ws("state")]); } finally { this.busy(-1); }
    this.render(false);
  }

  async act(a, el) {
    const s = this._s, d = el.dataset;
    switch (a) {
      case "tab": s.view = d.v; s.person = null; s.finger = null;
        if (d.v === "devices") { this.loadDoor(); this.loadBackups(); this.loadTags(); this.loadResponse(); } break;
      case "device": {
        s.entryId = d.e || el.value; s.door = null;
        try { s.state = await this.ws("state"); } catch (e) { this.toast(`${this.t("error")}: ${e.message || e}`, true); }
        this.loadDoor(); this.loadBackups(); this.loadResponse(); break;
      }
      case "open-person": s.person = Number(d.p); s.finger = null; s.view = "people"; break;
      case "back": s.person = null; s.finger = null; break;
      case "new-person": s.modal = { kind: "person", name: "", num: "" }; break;
      case "save-new-person": {
        const name = this.val("np-name"), num = this.val("np-num");
        const r = await this.rcall("person/save", { name, person: num ? Number(num) : null });
        s.modal = null; await this.refresh(); s.person = r.person; break;
      }
      case "toggle-person": await this.rcall("person/enable", { person: Number(d.p), enabled: el.checked }); await this.refresh(); return;
      case "toggle-admin": await this.rcall("person/admin", { person: Number(d.p), admin: el.checked }); await this.refresh(); return;
      case "toggle-cat": await this.rcall("person/category_enable", { person: Number(d.p), digit: Number(d.d), enabled: el.checked }); await this.refresh(); return;
      case "save-identity": {
        await this.rcall("person/save", { person: s.person, name: this.val("id-name"), ha_person: this.val("id-ha") || null }, this.t("saved"));
        await this.refresh(); return;
      }
      case "delete-person": s.modal = { kind: "confirm", text: this.t("confirm_delete_person", { name: esc(this.findPerson(s.person)?.name || s.person) }),
        then: async () => { await this.rcall("person/delete", { person: s.person }); s.person = null; await this.refresh(); } }; break;
      case "finger": {
        const i = Number(d.i), f = this.fingerAt(i);
        if (f) s.finger = { id: f.id, physical: i };
        else { s.finger = null; this.openEnroll(i); }
        break;
      }
      case "finger-replace": {
        const f = this.fingersOf(this.findPerson(s.person)).find((x) => x.id === d.fid);
        if (f && f.finger != null) this.openEnroll(f.finger, f);
        break;
      }
      case "finger-sel": s.finger = { id: d.fid, physical: null }; break;
      case "finger-cat": {
        await this.rcall("finger/update", { person: s.person, finger_id: s.finger.id, digit: Number(el.value) }); await this.refresh(); return;
      }
      case "finger-place": {
        if (el.value === "") return;
        const fid = d.fid ?? s.finger?.id;
        await this.rcall("finger/update", { person: s.person, finger_id: fid, finger: Number(el.value) });
        s.finger = { id: fid, physical: Number(el.value) }; await this.refresh(); return;
      }
      case "finger-delete": {
        const fid = d.fid ?? s.finger?.id, v = d.v ? Number(d.v) : null;
        s.modal = { kind: "confirm", text: (v ? this.t("delete_format", { v }) : this.t("delete_fingerprint")) + " ?", then: async () => {
          await this.rcall("finger/delete", { person: s.person, finger_id: fid, ...(v ? { algorithm: v } : {}) });
          if (!v) s.finger = null; await this.refresh(); } };
        break;
      }
      case "enroll-start": {
        const m = s.modal;
        m.digit = Number(this.shadowRoot.querySelector("input[name=cat]:checked")?.value ?? 0);
        m.entry = this.shadowRoot.querySelector("input[name=reader]:checked")?.value;
        if (!m.entry) return;
        localStorage.setItem(LAST_READER, m.entry);
        if (m.entry === "usb") {
          if (!this.agentUsable(m.agent)) { this.toast(this.t("usb_not_ready"), true); return; }
          clearTimeout(m.probeTimer); await this.usbStart(m); break;
        }
        const r = await this.call("enroll/start", { entry_id: m.entry, person: m.person, digit: m.digit, physical: m.physical,
          ...(m.replace ? { replace: m.replace.id } : {}) });
        m.user_id = r.user_id; m.temp = r.temp ?? null; m.menu = r.menu ?? null; m.step = "wait"; m.preparing = r.state === "preparing"; break;
      }
      case "usb-launch": this.launchAgent("start"); return;
      case "usb-pair": this.launchAgent("pair", `?origin=${encodeURIComponent(location.origin)}`); return;
      case "usb-retry": Object.assign(s.modal, { step: "choose", usb: null, usbMode: false, error: null }); this.probeAgent(s.modal); break;
      case "enroll-cancel":
        if (s.modal?.step === "wait") {
          await this.ws("enroll/cancel", { entry_id: s.modal.entry }).catch(() => {});
          if (this.heldOnReader(s.modal)) this.toast(this.t("replace_restored"));
        }
        if (s.modal?.step === "usb") { this.usbStop(); await this.agent("/enroll/cancel", "POST").catch(() => {}); }
        s.modal = null; await this.refresh(); return;
      case "learn-card": s.modal = { kind: "card", fixed: !!d.p, person: d.p ? Number(d.p) : (s.person ?? this.persons()[0]?.num ?? null),
        digit: Number(d.d ?? 0), slot: d.s ?? "auto", card: d.card ? Number(d.card) : null, cardInput: d.card || "" }; break;
      case "card-save": {
        // The typed number wins; otherwise the card presented on a reader.
        const m = s.modal, typed = Number(this.val("card-no").replace(/\D/g, "")), card = typed || m.card || 0;
        if (!(card > 0)) { this.toast(this.t("card_missing"), true); return; }
        const slot = this.val("card-slot");
        await this.rcall("credential/set", { person: Number(this.val("card-person")), digit: Number(this.val("card-digit")), card,
          slot: slot === "auto" ? null : Number(slot) }, this.t("saved"));
        s.modal = null; await this.refresh(); break;
      }
      case "card-remove": await this.rcall("credential/set", { person: Number(d.p), digit: Number(d.d), card: null, slot: Number(d.s ?? 0) }); await this.refresh(); return;
      case "code-edit": s.modal = { kind: "code", person: Number(d.p), digit: Number(d.d) }; break;
      case "code-save": {
        const m = s.modal; await this.rcall("credential/set", { person: m.person, digit: m.digit, code: this.val("code-val") }, this.t("saved"));
        s.modal = null; await this.refresh(); break;
      }
      case "code-remove": await this.rcall("credential/set", { person: Number(d.p), digit: Number(d.d), code: null }); await this.refresh(); return;
      case "assign": s.modal = { kind: "assign", item: d.q }; break;
      case "assign-save": {
        const m = s.modal, q = (s.ref?.quarantine || []).find((x) => x.id === m.item);
        const data = { item: m.item, person: Number(this.val("as-person")), digit: Number(this.val("as-digit") || 0) };
        if (!data.person) return;
        if (q?.kind === "finger") { const v = this.val("as-finger"); if (v === "") { this.toast(this.t("which_finger"), true); return; } data.finger = Number(v); }
        if (q?.kind === "card") data.slot = null;
        await this.rcall("quarantine/assign", data, this.t("saved"));
        s.modal = null; await this.refresh(); break;
      }
      case "q-delete": s.modal = { kind: "confirm", text: `${this.t("delete")} ?`,
        then: async () => { await this.rcall("quarantine/delete", { item: d.q }); await this.refresh(); } }; break;
      case "align": s.modal = { kind: "confirm", text: `<b>${esc(this.t("align_title", { r: this.readerName(d.e) }))}</b><br><br>${esc(this.t("align_help"))}`,
        ok: this.t("align"), then: async () => {
          const r = await this.rcall("reader/align", { entry_id: d.e });
          this.toast(this.t("aligned_ok", { w: r.writes, q: r.to_assign })); await this.refresh(); } }; break;
      case "confirm-ok": { const m = s.modal; s.modal = null; this.render(); await m.then(); break; }
      case "close-modal":
        if (s.modal?.kind === "enroll" && s.modal.step === "usb") { this.usbStop(); this.agent("/enroll/cancel", "POST").catch(() => {}); }
        if (s.modal?.kind === "identify") {
          if (this.identifyActive(s.modal)) await this.ws("identify/cancel", { entry_id: s.modal.entry }).catch(() => {});
          s.modal = null; await this.refresh(); return;
        }
        s.modal = null; break;
      case "identify-start": {
        const physical = d.i === undefined || d.i === "" ? null : Number(d.i);
        const person = s.person ?? null;
        // The reader: chosen in this window (or in the enrollment window), or the only usable one.
        const usable = this.readers().filter((r) => r.algorithm && r.online && !r.busy);
        let entry = this.shadowRoot.querySelector("input[name=reader]:checked")?.value || d.e || null;
        if (!entry && usable.length === 1) entry = usable[0].entry_id;
        if (!entry) { s.modal = { kind: "identify", person, physical, entry: null, id: { state: "reader" } }; break; }
        s.modal = { kind: "identify", person, physical, entry, id: { state: "starting" } };
        this.render();
        try { s.modal.id = await this.ws("identify/start", { entry_id: entry, person, physical }); }
        catch (e) { s.modal.id = { state: "error", error: e.message || String(e) }; }
        break;
      }
      case "identify-confirm": {
        const r = s.modal.id, f = this.refFinger(r, s.modal.entry);
        const v = this.val("idf-physical"); const physical = v === "" || v == null ? null : Number(v);
        const dv = this.val("idf-digit"); const digit = dv === "" || dv == null ? null : Number(dv);
        if (f) {
          const upd = {};
          if (physical != null && physical !== f.finger) upd.finger = physical;
          if (digit != null && digit !== f.digit) upd.digit = digit;
          if (Object.keys(upd).length) await this.rcall("finger/update", { person: f.person, finger_id: f.id, ...upd });
        }
        s.modal = null; await this.refresh(); return;
      }
      case "identify-delete": {
        const f = this.refFinger(s.modal.id, s.modal.entry);
        if (!f) return;
        s.modal = { kind: "confirm", text: this.t("delete_fingerprint") + " ?", then: async () => {
          await this.rcall("finger/delete", { person: f.person, finger_id: f.id }); s.finger = null; await this.refresh(); } };
        break;
      }
      case "reload": {
        this.busy(1);
        try {
          [s.ref, s.state] = await Promise.all([this.rws("state"), this.ws("state", { refresh: true })]);
          await this.loadHistory();
        } catch (e) { this.toast(`${this.t("error")}: ${e.message || e}`, true); }
        finally { this.busy(-1); }
        if (s.view === "devices") { this.loadDoor(); this.loadBackups(); this.loadResponse(); }
        break;
      }
      case "filter": s.filter = d.f; break;
      case "door-pick": s.doorNo = Number(d.door) || 1; s.door = null; this.render(); await this.loadDoor(); return;
      case "door-ctl": await this.call("door/control", { door: Number(d.door || this._s.doorNo || 1), action: d.a, seconds: Number(this.val("open-for") || 5) }, this.t("saved")); return;
      case "door-save": {
        const v = {}; for (const k of ["relay_seconds", "sensor_type", "alarm_delay", "verify_mode", "free_passage_timezone"]) {
          const x = this.val("ds-" + k); if (x !== "") v[k] = Number(x); }
        v.close_and_lock = this.shadowRoot.getElementById("ds-close_and_lock").checked ? 1 : 0;
        await this.call("door/set", { door: this._s.doorNo || 1, settings: v }, this.t("saved")); await this.loadDoor(); return;
      }
      case "clock-sync": await this.call("clock/sync", {}, this.t("saved")); await this.loadDoor(); return;
      case "cats-save": await this.saveCategories(); return;
      case "settings-save": await this.saveSettings(); return;
      case "device-restart":
        s.modal = { kind: "confirm", text: esc(this.t("restart_confirm")), ok: this.t("restart_device"), then: async () => {
          await this.call("device/restart", {}, this.t("restart_sent")); await this.refresh(); } };
        break;
      case "measure-response": {
        const v = await this.call("device/response_time", {}); await this.refresh();
        if (v != null) this.toast(this.t("response_measured", { s: Number(v).toFixed(3) }));
        setTimeout(() => this.loadResponse(), 1500);  // the recorder writes the new state shortly after
        return;
      }
      case "rt-range": {
        s.rt = { ...(s.rt || {}), range: d.r, points: null }; this.render(); await this.loadResponse(); return;
      }
      case "backup-now": await this.call("backup/create", {}, this.t("saved")); await this.loadBackups(); return;
      case "backup-download": {
        const content = await this.call("backup/download", { name: d.n });
        const url = URL.createObjectURL(new Blob([content], { type: "application/json" }));
        const a = document.createElement("a"); a.href = url; a.download = d.n; a.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); return;
      }
      case "backup-restore": s.modal = { kind: "restore", name: d.n }; break;
      case "restore-ok": {
        const m = s.modal; const mode = this.shadowRoot.querySelector("input[name=mode]:checked").value;
        s.modal = null; this.render();
        await this.call("backup/restore", { name: m.name, mode }, this.t("saved")); await this.refresh(); await this.loadBackups(); return;
      }
      case "backup-import": this.shadowRoot.getElementById("import-file").click(); return;
      case "pair-open": s.modal = { kind: "pair", person: s.person, step: "choose" }; break;
      case "pair-start": {
        const m = s.modal; m.digit = Number(this.val("pair-digit") || 0);
        await this.call("phone/pair_start", { person: m.person, digit: m.digit }); m.step = "wait"; break;
      }
      case "pair-cancel": if (s.modal?.step === "wait") await this.ws("phone/pair_cancel").catch(() => {}); s.modal = null; await this.refresh(); return;
      case "phone-digit": await this.call("phone/update", { device_id: d.dev, digit: Number(el.value) }); await this.refresh(); return;
      case "phone-enabled": await this.call("phone/update", { device_id: d.dev, enabled: el.checked }); await this.refresh(); return;
      case "phone-remove": s.modal = { kind: "confirm", text: `${this.t("remove")} ${esc(d.name)} ?`,
        then: async () => { await this.call("phone/remove", { device_id: d.dev }); await this.refresh(); } }; break;
      case "tags-save": {
        const tags = {};
        this.shadowRoot.querySelectorAll("input[data-tag]").forEach((c) => {
          if (c.checked) tags[c.dataset.tag] = { door: Number(this.val("tag-door-" + c.dataset.idx) || 1) }; });
        await this.call("tags/save", { tags }, this.t("saved")); await this.refresh(); return;
      }
      case "cat-type": this.render(); return;
      default: return;
    }
    this.render();
  }

  val(id) { const e = this.shadowRoot.getElementById(id); return e ? e.value.trim() : ""; }
  chk(id) { const e = this.shadowRoot.getElementById(id); return !!(e && e.checked); }

  fingersOf(person) { return person?.fingers || []; }
  fingerAt(i) { return this.fingersOf(this.findPerson(this._s.person)).find((f) => f.finger === i); }
  /** The reference finger an identification found: (UserID, slot) on the reader shown. */
  refFinger(r, entry = this._s.entryId) {
    for (const p of this.persons()) for (const f of p.fingers) {
      const at = (f.at || {})[entry];
      if (at && at[0] === r.user_id && at[1] === r.finger_id) return { ...f, person: p.num };
    }
    return null;
  }

  identifyActive(m) { return ["starting", "waiting", "unknown", "isolating", "again", "notyet", "other", "restoring"].includes(m?.id?.state); }

  /** ``old``: the fingerprint of this finger to replace; it stays until the new one is saved. */
  openEnroll(physical, old = null) {
    // The reader used last time is chosen again (the USB reader of the PC included): the
    // agent is only looked for once the USB reader is chosen (no local network request,
    // nor browser prompt, for the other readers).
    const usable = (r) => r.algorithm && r.online && r.state === "aligned" && !r.busy;
    const last = localStorage.getItem(LAST_READER);
    const reader = last === "usb" || this.readers().some((r) => r.entry_id === last && usable(r)) ? last
      : this.readers().find(usable)?.entry_id || "usb";
    this._s.modal = { kind: "enroll", person: this._s.person, physical, step: "choose", reader, cat: String(old?.digit ?? 0),
      replace: old ? { id: old.id, rev: old.rev, formats: old.formats } : null };
    if (reader === "usb") this.probeAgent(this._s.modal);
  }

  /** The fingerprint to replace was in the format of the reader: taken off it for the enrollment. */
  heldOnReader(m) {
    const algo = this.readers().find((r) => r.entry_id === m.reader)?.algorithm;
    return !!m.replace && m.replace.formats.includes(algo);
  }

  /** Administrator's fingerprint taken off the terminal: what else opens its menu. */
  menuAccess(m) {
    if (!m.menu || m.step !== "wait") return "";
    const by = new Map();
    for (const c of m.menu) {
      const what = c.kind === "card" ? this.t("menu_card") : c.kind === "code" ? this.t("menu_code")
        : c.finger == null ? this.t("finger_to_specify") : this.fingerName(c.finger);
      by.set(c.person, { name: c.name, list: [...(by.get(c.person)?.list || []), what] });
    }
    const l = [...by].map(([num, c]) => `<b>${esc(c.list.join(", "))}</b>${num === m.person ? "" : ` (${esc(c.name || this.t("person_no", { n: num }))})`}`).join(" ; ");
    return `<div class="detail" style="margin:0"><div>${this.t("replace_menu", { l })}</div></div>`;
  }

  /** The fingerprint just enrolled, once the reference holds it (not the one it replaces). */
  enrolledFinger(m) {
    if (!["spread", "done"].includes(m.step)) return null;
    const f = this.fingersOf(this.findPerson(m.person)).find((x) => x.finger === m.physical);
    return f && !(m.replace && f.id === m.replace.id && f.rev === m.replace.rev) ? f : null;
  }

  /** A reader or category picked in the enrollment window: kept across re-renders. */
  pickEnroll(name, value) {
    const m = this._s.modal;
    if (m?.kind !== "enroll" || m.step !== "choose") return;
    if (name === "cat") { m.cat = value; return; }
    m.reader = value;
    if (value === "usb") this.probeAgent(m);
    else clearTimeout(m.probeTimer);
    this.render();
  }

  // ------------------------------------------------- USB reader (zkenroll-agent)
  async agent(path, method = "GET") {
    const r = await fetch(AGENT_URL + path, { method, cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!r.ok && r.status !== 409) throw new Error(`HTTP ${r.status}`);
    return { status: r.status, body: await r.json() };
  }

  // Followed every 2 s while the reader is being chosen: the window updates by itself while the
  // user installs, starts or allows the agent.
  async probeAgent(m) {
    clearTimeout(m.probeTimer);
    let a;
    try { a = (await this.agent("/status")).body; } catch (e) { a = { absent: true }; }
    if (!a.absent) localStorage.setItem(AGENT_SEEN, "1");
    else if (!m.agent && !m.autoStart && localStorage.getItem(AGENT_SEEN)) {
      // The agent was already used in this browser: start it at once, still within the click
      // that opened the window (the browser asks to open zkenroll-agent unless always allowed).
      m.autoStart = Date.now();
      this.launchAgent("start");
    }
    let changed = JSON.stringify(a) !== JSON.stringify(m.agent);
    if (m.autoStart && !m.autoStartOver && Date.now() - m.autoStart >= 20000) changed = m.autoStartOver = true;
    m.agent = a;
    if (this._s.modal !== m || m.step !== "choose" || m.reader !== "usb") return;
    if (changed) this.render();
    m.probeTimer = setTimeout(() => this.probeAgent(m), 2000);
  }

  /** absent | old | unpaired | driver | noreader | ready (null while looking). */
  agentState(a) {
    if (!a) return null;
    if (a.absent) return "absent";
    if (versionBelow(a.version, AGENT_MIN_VERSION)) return "old";
    if (!a.paired) return "unpaired";
    if (a.sdk !== "ok") return "driver";
    if (!(a.readers > 0) && !a.busy) return "noreader";
    return "ready";
  }

  agentUsable(a) { return this.agentState(a) === "ready"; }

  /** Opens a zkenroll:// link (the browser asks to open zkenroll-agent). Runs within the click. */
  launchAgent(action, query = "") {
    const a = document.createElement("a");
    a.href = `zkenroll://${action}${query}`;
    a.style.display = "none";
    this.shadowRoot.appendChild(a);
    a.click();
    a.remove();
  }

  renderUsbGuide(m) {
    const st = this.agentState(m.agent);
    if (!st || st === "ready") return "";
    const box = (title, body) => `<div style="border:1px solid var(--zk-line);border-radius:12px;padding:12px 14px;margin-top:4px">
      <b style="font-weight:500">${title}</b>${body}</div>`;
    const ol = (items) => `<ol style="margin:8px 0 0;padding-left:20px;line-height:1.5">${items.map((i) => `<li style="margin-bottom:4px">${i}</li>`).join("")}</ol>`;
    const dl = `<a class="btn" href="${AGENT_DOWNLOAD}" target="_blank" rel="noopener" style="text-decoration:none;display:inline-block">${this.t("usb_g_i1")}</a>`;
    const buy = `<div class="muted" style="margin-top:6px">${this.t("usb_g_buy")}</div>`;
    if (st === "absent") return box(this.t("usb_g_absent_title"), `${buy}
      <div style="margin-top:10px;padding:12px 14px;border-radius:10px;background:color-mix(in srgb, var(--zk-accent) 10%, transparent);border:1px solid color-mix(in srgb, var(--zk-accent) 40%, transparent)">
        <b style="font-weight:500">${this.t("usb_g_running")}</b>
        <div style="margin-top:8px"><button class="btn primary" data-act="usb-launch" style="font-size:15px;padding:10px 18px">▶ ${this.t("usb_g_start")}</button></div>
        <div class="muted" style="margin-top:8px">${this.t("usb_g_running_hint")}</div></div>
      <div style="margin-top:14px"><b style="font-weight:500">${this.t("usb_g_install")}</b></div>
      ${ol([`${dl} <span class="muted">${this.t("usb_g_i1b")}</span>`, this.t("usb_g_i2"), this.t("usb_g_i3"), this.t("usb_g_i4"), this.t("usb_g_i5")])}
      <div class="muted" style="margin-top:8px">${this.t("usb_g_lna")}</div>`);
    if (st === "old") return box(esc(this.t("usb_g_old_title", { v: m.agent.version, min: AGENT_MIN_VERSION })),
      `<div style="margin-top:8px">${this.t("usb_g_old")}</div><div style="margin-top:8px">${dl.replace('class="btn"', 'class="btn primary"')}</div>`);
    if (st === "unpaired") return box(this.t("usb_g_pair_title"),
      ol([this.t("usb_g_p1"), this.t("usb_g_p2"), this.t("usb_g_p3", { o: esc(location.origin) }), this.t("usb_g_p4")])
      + `<div style="margin-top:8px"><button class="btn primary" data-act="usb-pair">${this.t("usb_g_pair_btn")}</button></div>`);
    if (st === "driver") return box(this.t("usb_g_driver_title"), ol([
      `${this.t("usb_g_d1")} <a class="btn" href="${DRIVER_URL}" target="_blank" rel="noopener" style="text-decoration:none;display:inline-block">${this.t("usb_g_d1btn")}</a>`,
      this.t("usb_g_d2"), this.t("usb_g_d3"), this.t("usb_g_d4")]));
    return box(this.t("usb_g_noreader_t"), `<div style="margin-top:8px">${this.t("usb_g_noreader")}</div>${buy}`);
  }

  async usbStart(m) {
    let r;
    try { r = await this.agent("/enroll", "POST"); } catch (e) { m.agent = { absent: true }; this.render(); return; }
    if (r.status === 409) { this.toast(this.t("usb_busy"), true); return; }
    m.step = "usb"; m.usb = r.body; m.usbLost = 0; m.usbMode = true;
    clearInterval(this._usbTimer);
    this._usbTimer = setInterval(() => this.usbPoll(m), 300);
  }

  usbStop() { clearInterval(this._usbTimer); this._usbTimer = null; }

  async usbPoll(m) {
    if (this._s.modal !== m || m.step !== "usb") { this.usbStop(); return; }
    if (m.polling) return;
    m.polling = true;
    try {
      const j = (await this.agent("/enroll")).body;
      m.usbLost = 0; m.usb = j;
      if (j.state === "done") { this.usbStop(); await this.usbImport(m, j); }
      else if (!AGENT_RUNNING.includes(j.state)) { this.usbStop(); m.step = "usb_end"; }
    } catch (e) {
      if (++m.usbLost >= 10) { this.usbStop(); m.step = "usb_end"; m.usb = { state: "error", code: "lost" }; }
    } finally { m.polling = false; }
    if (this._s.modal === m) this.render();
  }

  async usbImport(m, j) {
    m.step = "usb_saving"; this.render();
    try {
      await this.rcall("finger/import", { person: m.person, digit: m.digit, finger: m.physical, template: j.template,
        ...(m.replace ? { replace: m.replace.id } : {}) });
    } catch (e) {
      m.step = "error"; m.error = e.message || e.code || String(e); return;
    } finally {
      j.template = null;                 // the template is not kept in the page
      this.agent("/enroll/collected", "POST").catch(() => {});
    }
    m.step = "spread"; this._reloadRef();
  }

  renderUsb(m) {
    const j = m.usb || {};
    const dots = `<div class="row">${[1, 2, 3].map((i) => {
      const done = j.state === "done" || i < j.step || (i === j.step && j.state === "lift_finger");
      return `<span style="display:inline-block;width:22px;height:22px;border-radius:50%;background:${done ? "#067647" : "var(--zk-line)"}"></span>`;
    }).join("")}</div>`;
    if (m.step === "usb_saving") return `${dots}<div class="row"><span class="spin"></span>${this.t("usb_saving")}</div>`;
    if (m.step === "usb_end") {
      const msg = j.state === "cancelled" ? this.t("usb_cancelled") : this.t("usb_err_" + (j.code || "lost"));
      return `<div class="row" style="color:#b42318">${esc(msg)}</div>`;
    }
    const text = j.state === "lift_finger" ? this.t("usb_lift") : j.state === "other_finger" ? this.t("usb_other")
      : this.t(j.step > 1 ? "usb_again" : "usb_place", { n: j.step || 1 });
    return `${dots}<div class="row"><span class="spin"></span><b style="font-weight:500">${esc(text)}</b></div>`;
  }

  async loadDoor() {
    const doors = this._s.state?.device?.doors || 1;
    if (!(this._s.doorNo >= 1 && this._s.doorNo <= doors)) this._s.doorNo = 1;
    try { this._s.door = await this.ws("door/get", { door: this._s.doorNo }); } catch (e) { this._s.door = null; }
    this.render();
  }

  async loadTags() {
    try { this._s.haTags = await this._hass.connection.sendMessagePromise({ type: "tag/list" }); } catch (e) { this._s.haTags = []; }
    this.render();
  }

  async loadResponse() {
    // History of the response time sensor, read from Home Assistant's recorder: raw states
    // (one measure per hour, plus "Measure now") up to 7 days, hourly / daily statistics beyond.
    const s = this._s, id = s.state?.response_entity;
    const rt = s.rt || (s.rt = { range: "7d" });
    const days = { "24h": 1, "7d": 7, "30d": 30, "1y": 365 }[rt.range] || 7;
    const end = new Date(), start = new Date(end.getTime() - days * 864e5);
    const send = (m) => this._hass.connection.sendMessagePromise(m);
    let points = [], kind = "raw", error = null;
    try {
      if (!id) throw new Error("no sensor");
      const raw = async () => {
        const r = await send({ type: "history/history_during_period", start_time: start.toISOString(), end_time: end.toISOString(),
          entity_ids: [id], minimal_response: true, no_attributes: true, significant_changes_only: false });
        // A state holds until the next one; "unknown" / "unavailable" break the line.
        return (r[id] || []).map((x) => ({ t: (x.lu ?? x.lc) * 1000, v: Number.parseFloat(x.s) }));
      };
      if (days <= 7) {
        points = await raw();
      } else {
        kind = days > 31 ? "day" : "hour";
        const r = await send({ type: "recorder/statistics_during_period", start_time: start.toISOString(), end_time: end.toISOString(),
          statistic_ids: [id], period: kind, types: ["mean", "min", "max"], units: {} });
        points = (r[id] || []).map((x) => ({ t: typeof x.start === "number" ? x.start : Date.parse(x.start), v: x.mean, min: x.min, max: x.max }))
          .filter((p) => p.v != null);
        // No statistics yet (they are compiled every hour): show the measurements themselves.
        if (!points.length) { points = await raw(); kind = "raw"; }
      }
    } catch (e) { error = "no_recorder"; points = []; }
    if (s.rt !== rt || rt.range !== (s.rt?.range)) return;  // another period was chosen meanwhile
    Object.assign(rt, { points, kind, error, start: start.getTime(), end: end.getTime() });
    this.render();
  }

  renderResponseChart() {
    const rt = this._s.rt || { range: "7d" }, st = this._s.state;
    const thr = st?.slow_threshold ?? 0.5;
    const ranges = ["24h", "7d", "30d", "1y"].map((r) =>
      `<button class="btn sm ${rt.range === r ? "primary" : ""}" data-act="rt-range" data-r="${r}">${this.t("rt_" + r)}</button>`).join("");
    const head = `<div class="row" style="flex-wrap:wrap;gap:6px"><h2 style="margin:0 auto 0 0">${this.t("rt_history")}</h2>${ranges}</div>`;
    if (rt.points == null) return `${head}<div class="muted" style="margin-top:8px">${this.t("rt_loading")}</div>`;
    if (rt.error) return `${head}<div class="muted" style="margin-top:8px">${this.t("rt_no_recorder")}</div>`;
    const pts = rt.points, finite = pts.filter((p) => Number.isFinite(p.v));
    if (!finite.length) return `${head}<div class="muted" style="margin-top:8px">${this.t("rt_no_data")}</div>`;
    // Drawn at the real width of the card (1 SVG unit = 1 px): readable text on a phone too.
    const W = Math.round(Math.max(300, Math.min(900, this.offsetWidth < 760 ? this.offsetWidth - 70 : 640)));
    const H = 220, L = 46, R = 12, T = 12, B = 28, t0 = rt.start, t1 = rt.end;
    const top = Math.max(thr * 1.15, ...finite.map((p) => Math.max(p.v, p.max ?? 0)) .map((v) => v * 1.1));
    const step = [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10].find((x) => top / x <= 5) || 20;
    const ymax = Math.ceil(top / step) * step;
    const x = (t) => (L + (Math.min(Math.max(t, t0), t1) - t0) / (t1 - t0) * (W - L - R)).toFixed(1);
    const y = (v) => (T + (1 - v / ymax) * (H - T - B)).toFixed(1);
    const [lang, to] = haTimeOpts(this._hass);
    const fmtTick = (t) => new Date(t).toLocaleString(lang, rt.range === "24h" ? { ...to, hour: "2-digit", minute: "2-digit" }
      : { ...to, ...(rt.range === "1y" ? { month: "short", year: "2-digit" } : { day: "2-digit", month: "2-digit" }) });
    const fmtFull = (t) => new Date(t).toLocaleString(lang, { ...to, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    const nf = (v, d = 3) => Number(v).toLocaleString(lang, { minimumFractionDigits: d, maximumFractionDigits: d });
    let grid = "";
    for (let v = 0; v <= ymax + 1e-9; v += step) {
      grid += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--zk-line)" stroke-width="1"/>
        <text x="${L - 6}" y="${y(v)}" dy="4" text-anchor="end" font-size="11" fill="var(--zk-muted)">${nf(v, step < 0.1 ? 2 : 1)}</text>`;
    }
    for (let i = 0; i <= 4; i++) {
      if (W < 420 && i % 2) continue;  // fewer date labels on a phone
      const t = t0 + (t1 - t0) * i / 4;
      grid += `<text x="${x(t)}" y="${H - 8}" text-anchor="${i === 0 ? "start" : i === 4 ? "end" : "middle"}" font-size="11" fill="var(--zk-muted)">${esc(fmtTick(t))}</text>`;
    }
    let lines = "", band = "", dots = "", summary = "", legend = "";
    if (rt.kind === "raw") {
      // Step line: each measure holds until the next one (or until "unknown").
      let seg = [];
      const flush = () => { if (seg.length) lines += `<polyline points="${seg.join(" ")}" fill="none" stroke="var(--zk-accent)" stroke-width="2"/>`; seg = []; };
      pts.forEach((p, i) => {
        if (!Number.isFinite(p.v)) { flush(); return; }
        const next = pts[i + 1] ? pts[i + 1].t : t1;
        seg.push(`${x(p.t)},${y(p.v)}`, `${x(next)},${y(p.v)}`);
        dots += `<circle cx="${x(p.t)}" cy="${y(p.v)}" r="3" fill="var(--zk-accent)"><title>${esc(fmtFull(p.t))} · ${nf(p.v)} s</title></circle>`;
        if (!pts[i + 1] || !Number.isFinite(pts[i + 1].v)) flush();
      });
      flush();
      const sorted = finite.map((p) => p.v).sort((a, b) => a - b);
      summary = this.t("rt_summary", { n: finite.length, m: nf(sorted[Math.floor(sorted.length / 2)]), x: nf(sorted[sorted.length - 1]) });
    } else {
      const gap = (rt.kind === "day" ? 864e5 : 36e5) * 1.5;
      let seg = [], up = [], down = [];
      const flush = () => {
        if (seg.length) lines += `<polyline points="${seg.join(" ")}" fill="none" stroke="var(--zk-accent)" stroke-width="2"/>`;
        if (up.length) band += `<polygon points="${[...up, ...down.reverse()].join(" ")}" fill="var(--zk-accent)" fill-opacity="0.16"/>`;
        seg = []; up = []; down = [];
      };
      finite.forEach((p, i) => {
        if (i && p.t - finite[i - 1].t > gap) flush();
        seg.push(`${x(p.t)},${y(p.v)}`); up.push(`${x(p.t)},${y(p.max ?? p.v)}`); down.push(`${x(p.t)},${y(p.min ?? p.v)}`);
        dots += `<circle cx="${x(p.t)}" cy="${y(p.v)}" r="6" fill="transparent"><title>${esc(fmtFull(p.t))} · ${nf(p.v)} s (min ${nf(p.min ?? p.v)}, max ${nf(p.max ?? p.v)})</title></circle>`;
      });
      flush();
      const mean = finite.reduce((a, p) => a + p.v, 0) / finite.length;
      summary = this.t("rt_summary_stats", { m: nf(mean), x: nf(Math.max(...finite.map((p) => p.max ?? p.v))) });
      legend = this.t(rt.kind === "day" ? "rt_band_day" : "rt_band");
    }
    const restarts = (st?.restart_history || []).filter((r) => { const t = Date.parse(r.time); return t >= t0 && t <= t1; });
    const marks = restarts.map((r) => { const t = Date.parse(r.time);
      return `<line x1="${x(t)}" x2="${x(t)}" y1="${T}" y2="${H - B}" stroke="var(--zk-muted)" stroke-width="1.5" stroke-dasharray="3 3"><title>${esc(fmtFull(t))} · ${esc(this.t("rt_restart", { r: this.t("restart_" + r.reason) }))}</title></line>`; }).join("");
    const thrLine = `<line x1="${L}" x2="${W - R}" y1="${y(thr)}" y2="${y(thr)}" stroke="#d92d20" stroke-width="1.5" stroke-dasharray="6 4"/>
      <text x="${W - R}" y="${y(thr)}" dy="-5" text-anchor="end" font-size="11" fill="#d92d20">${esc(this.t("rt_threshold", { s: nf(thr, 1) }))}</text>`;
    return `${head}
      <div style="overflow-x:auto;margin-top:8px"><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(this.t("rt_history"))}" style="max-width:100%;height:auto;display:block">
        ${grid}${band}${thrLine}${marks}${lines}${dots}</svg></div>
      <div class="muted" style="font-size:12px">${esc(summary)}${legend ? ` · ${esc(legend)}` : ""}${restarts.length ? ` · ${esc(this.t("rt_restarts"))}` : ""}</div>`;
  }

  async loadBackups() {
    try { this._s.backups = await this.ws("backup/list"); } catch (e) { this._s.backups = []; }
    this.render();
  }

  async saveSettings() {
    // Saved as soon as a field changes (no Save button): toggles at once, text fields on blur / Enter.
    const st = this._s.state;
    if (this._s.view === "settings") {
      await this.rcall("settings/save", { notify_keypad: this.chk("notify-keypad"), panel_title: this.val("panel-title") }, this.t("saved"));
    } else {
      const keep = Number(this.val("bk-keep")) || st?.settings?.backup?.keep || 30;
      const poll = Number((this.val("poll-interval") || "").replace(",", ".")) || st?.settings?.poll_interval || 1;
      await this.call("settings/save", {
        backup: { on_change: this.chk("bk-change"), nightly: this.chk("bk-nightly"), keep: Math.min(500, Math.max(1, Math.round(keep))) },
        maintenance: { nightly_restart: this.chk("mt-nightly"), slow_restart: this.chk("mt-slow") },
        poll_interval: Math.min(3, Math.max(0.3, poll)) }, this.t("saved"));
    }
    await this.refresh();
  }

  async saveCategories() {
    const out = {};
    for (let d = 0; d <= 9; d++) {
      const type = d === 0 ? "open" : this.val(`ct-type-${d}`);
      if (!type) continue;
      const second = this.val(`ct-second-${d}`);
      out[String(d)] = { type, name: this.val(`ct-name-${d}`) || this.t("type_" + type), relay: this.chk(`ct-relay-${d}`),
        second: second === "" ? null : Number(second) };
      if (type === "toggle") Object.assign(out[String(d)], { entity_id: this.val(`ct-entity-${d}`),
        on: Number(this.val(`ct-on-${d}`) || 0), off: Number(this.val(`ct-off-${d}`) || 0) });
    }
    const data = { categories: out, second_window: Number(this.val("second-window") || 5) };
    if (!this.persons().length) data.numbering = this.val("numbering") || "category";
    await this.rcall("categories/save", data, this.t("saved"));
    await this.refresh();
  }

  async importFile(file) {
    const content = await file.text();
    await this.call("backup/import", { content }, this.t("saved"));
    await this.loadBackups();
  }

  // ------------------------------------------------------------------- render
  // Values typed in inputs survive re-renders (live events) while the screen stays the same.
  context() {
    const s = this._s;
    return `${s.entryId}|${s.view}|${s.person}|${s.finger ? s.finger.id : ""}|${s.modal ? s.modal.kind + ":" + (s.modal.step || "") : ""}`;
  }

  captureInputs() {
    const out = {};
    this.shadowRoot.querySelectorAll("input[id], select[id]").forEach((e) => {
      if (e.type !== "file") out[e.id] = e.type === "checkbox" ? e.checked : e.value;
    });
    const radios = {};
    this.shadowRoot.querySelectorAll("input[type=radio]:checked").forEach((e) => { radios[e.name] = e.value; });
    const active = this.shadowRoot.activeElement;
    return { values: out, radios, focus: active && active.id ? active.id : null };
  }

  restoreInputs(saved) {
    for (const [id, v] of Object.entries(saved.values)) {
      const e = this.shadowRoot.getElementById(id);
      if (!e || e.dataset.act) continue;
      if (e.type === "checkbox") e.checked = v; else e.value = v;
    }
    for (const [name, v] of Object.entries(saved.radios)) {
      const e = this.shadowRoot.querySelector(`input[type=radio][name="${name}"][value="${v}"]`);
      if (e) e.checked = true;
    }
    if (saved.focus) {
      const e = this.shadowRoot.getElementById(saved.focus);
      if (e) { e.focus(); if (e.setSelectionRange && e.type !== "number") try { e.setSelectionRange(e.value.length, e.value.length); } catch (x) { /* */ } }
    }
  }

  render(keepInputs = true) {
    const s = this._s, root = this.shadowRoot;
    const scroll = window.scrollY;
    const ctx = this.context();
    const saved = keepInputs && this._ctx === ctx ? this.captureInputs() : null;
    this._ctx = ctx;
    let body;
    if (s.loading) body = `<main><p class="muted">${this.t("loading")}</p></main>`;
    else if (!s.entryId) body = `<main><div class="card">${this.t("no_device")}</div></main>`;
    else if (s.ref && s.ref.ready === false) body = `<main><div class="card">${this.t("loading")}</div></main>`;
    else if (s.view === "people") body = s.person != null && this.findPerson(s.person) ? this.renderPerson() : this.renderPeople();
    else if (s.view === "assign") body = this.renderAssign();
    else if (s.view === "activity") body = this.renderActivity();
    else if (s.view === "devices") body = this.renderDevices();
    else body = this.renderSettings();
    root.innerHTML = `<style>${STYLE}</style>${this.renderHeader()}${body}${this.renderModal()}
      ${this._toast ? `<div class="toast ${this._toast.err ? "err" : ""}">${esc(this._toast.msg)}</div>` : ""}
      <input type="file" id="import-file" accept="application/json" hidden>`;
    this.bind();
    if (saved) this.restoreInputs(saved);
    window.scrollTo(0, scroll);
  }

  bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-act]").forEach((el) => {
      const ev = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "click";
      el.addEventListener(ev, (e) => {
        // A button inside a clickable row acts alone: the row is not opened as well.
        if (ev === "click") { e.preventDefault(); e.stopPropagation(); }
        this.act(el.dataset.act, el).catch(() => {});
      });
    });
    root.querySelectorAll("input[name=reader], input[name=cat]").forEach((el) =>
      el.addEventListener("change", () => this.pickEnroll(el.name, el.value)));
    const search = root.getElementById("search");
    if (search) search.addEventListener("input", () => { this._s.search = search.value; this.render(); });
    const pf = root.getElementById("person-filter");
    if (pf) pf.addEventListener("change", () => { this._s.personFilter = pf.value; this.render(); });
    const rf = root.getElementById("reader-filter");
    if (rf) rf.addEventListener("change", () => { this._s.readerFilter = rf.value; this.render(); });
    const file = root.getElementById("import-file");
    file.addEventListener("change", () => { if (file.files[0]) this.importFile(file.files[0]).catch(() => {}); });
    const slot = root.getElementById("menu-slot");
    if (slot) {
      if (!this._menu) this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass; this._menu.narrow = this._narrow;
      slot.appendChild(this._menu);
    }
    root.querySelectorAll("select[id^=ct-type-]").forEach((sel) => sel.addEventListener("change", () => {
      const row = root.getElementById("ct-toggle-" + sel.id.slice(8)); if (row) row.hidden = sel.value !== "toggle"; }));
    for (const id of ["bk-change", "bk-nightly", "bk-keep", "notify-keypad", "panel-title", "poll-interval", "mt-nightly", "mt-slow", "sync-readers"]) {
      const el = root.getElementById(id);
      if (el) el.addEventListener("change", () => this.saveSettings().catch(() => {}));
    }
    const cardIn = root.getElementById("card-no");
    if (cardIn) cardIn.addEventListener("input", () => { this._s.modal.cardInput = cardIn.value; });
    // A card presented meanwhile re-renders the dialog: keep what was chosen.
    for (const [id, key] of [["card-person", "person"], ["card-digit", "digit"], ["card-slot", "slot"]]) {
      const sel = root.getElementById(id);
      if (sel && sel.tagName === "SELECT") sel.addEventListener("change", () => {
        if (this._s.modal) this._s.modal[key] = key === "slot" ? sel.value : Number(sel.value); });
    }
  }

  renderHeader() {
    const s = this._s, readers = this.readers();
    const nAssign = (s.ref?.quarantine || []).length;
    const tabs = ["people", "assign", "activity", "devices", "settings"].map((v) =>
      `<button class="tab ${s.view === v ? "on" : ""}" data-act="tab" data-v="${v}">${this.t("tab_" + v)}${v === "assign" && nAssign ? `<span class="badge">${nAssign}</span>` : ""}</button>`).join("");
    // Top right: every reader set up in Home Assistant, one per line, with its status. One that
    // did not answer at startup is not in readers() but is offline all the same. What runs on
    // a reader is said on its line; the periodic check is routine: not shown.
    const kinds = ["sync", "enrollment", "identification", "journal"];
    const lines = [...readers, ...(s.ref?.not_loaded || [])].sort((a, b) => a.name.localeCompare(b.name)).map((r) => {
      const doing = r.online && [r.busy, r.activity].find((k) => kinds.includes(k));
      const color = !r.online ? "#b42318" : doing ? "#b54708" : "#067647";
      return `<b>${esc(r.name)}</b><span style="color:${color}">${doing ? `<span class="spin" style="width:9px;height:9px;border-width:2px;vertical-align:-1px"></span>` : "●"} ${this.t(!r.online ? "offline" : doing ? "act_" + doing : "online")}</span>`;
    }).join("");
    return `<header><div class="bar"><span id="menu-slot"></span><h1>${esc(s.ref?.settings?.panel_title || this.t("title"))}</h1>
      ${s.ref ? `<button class="btn sm status" data-act="reload" title="${this.t("reload")}" aria-label="${this.t("reload")}">↻ ${this.t("reload")}</button>` : ""}
      ${lines ? `<button class="rlist" data-act="tab" data-v="devices">${lines}</button>` : ""}
      </div><nav>${tabs}</nav></header>`;
  }

  catPill(digit, label) {
    const c = this.color(digit);
    return `<span class="pill" style="background:${c}1f;color:${c}">${esc(label)}</span>`;
  }

  lastOf(num) {
    const e = this._s.history.find((h) => this.mine(h) && h.person === num && (h.result === "granted" || h.result === "action"));
    return e ? `${this.fmtTime(e.time)} · ${esc(e.category || this.t("method_" + e.method))}` : this.t("never");
  }

  maxCards() { return this._s.ref?.max_cards || 1; }

  /** Card slots of a category (missing ones shown empty). */
  cardSlots(c) {
    const cards = c?.cards || (c ? [{ slot: 0, user_id: c.user_id, card: c.card }] : []);
    return Array.from({ length: this.maxCards() }, (_, i) => cards.find((k) => k.slot === i) || { slot: i, card: null });
  }

  cardCount(c) { return (c?.cards || (c?.card ? [c] : [])).filter((k) => k.card).length; }

  /** Alerts at the top of the people tab: readers isolated, fingers not in every format, items to assign, fingers to specify. */
  renderAlerts() {
    const al = this._s.ref?.alerts || {}, out = [];
    const isolated = (al.isolated || []).length, missing = (al.fingers_missing || []).length, assign = al.to_assign || 0;
    const unplaced = this.persons().reduce((n, p) => n + p.fingers.filter((f) => f.finger == null).length, 0);
    if (isolated) out.push(`<div class="alert grey"><span style="flex:1">${this.t("alert_isolated", { n: isolated })}</span><button class="btn sm" data-act="tab" data-v="devices">${this.t("see")}</button></div>`);
    if (assign) out.push(`<div class="alert"><span style="flex:1">${this.t("alert_assign", { n: assign })}</span><button class="btn sm" data-act="tab" data-v="assign">${this.t("see")}</button></div>`);
    if (missing) out.push(`<div class="alert"><span style="flex:1">${this.t("alert_missing", { n: missing })}</span></div>`);
    if (unplaced) out.push(`<div class="alert"><span style="flex:1">${this.t("alert_unplaced", { n: unplaced })}</span></div>`);
    return out.join("");
  }

  renderPeople() {
    const persons = this.persons();
    const q = this._s.search.toLowerCase();
    const list = persons.filter((p) => !q || (p.name || "").toLowerCase().includes(q) || String(p.num).includes(q));
    const nf = persons.reduce((n, p) => n + p.fingers.length, 0);
    const nc = persons.reduce((n, p) => n + p.categories.reduce((m, c) => m + this.cardCount(c), 0), 0);
    const rows = list.map((p) => {
      const cats = p.categories.map((c) => this.catPill(c.digit, `${this.catName(c.digit)} · ${p.fingers.filter((f) => f.digit === c.digit).length}`)).join(" ");
      const card = p.categories.reduce((n, c) => n + this.cardCount(c), 0), code = p.categories.some((c) => c.has_code);
      const unplaced = p.fingers.some((f) => f.finger == null);
      return `<tr class="click" data-act="open-person" data-p="${p.num}">
        <td><div class="row" style="flex-wrap:nowrap"><span class="avatar" style="background:${this.color(p.num)}">${esc((p.name || "?")[0].toUpperCase())}</span>
          <div><b style="font-weight:500">${esc(p.name || this.t("person_no", { n: p.num }))}</b>${p.admin && this.roleReaders().length ? ` <span class="pill" style="background:#eef2ff;color:#3538cd">${this.t("admin")}</span>` : ""}<div class="muted">${this.t("person_no", { n: p.num })}${unplaced ? ` · <span style="color:#b45309">${this.t("finger_to_specify")}</span>` : ""}</div></div></div></td>
        ${this.plain() ? `<td>${p.fingers.length}</td>` : `<td><div class="row" style="gap:6px">${cats}</div></td>`}
        <td><div class="row" style="gap:8px;flex-wrap:nowrap"><span style="min-width:24px">${card || this.t("none")}</span>
          <button class="btn sm" style="white-space:nowrap" data-act="learn-card" data-p="${p.num}">${this.t("learn_card")}</button></div></td><td>${code ? this.t("yes") : this.t("none")}</td>
        <td>${this.dots(this.personStatus(p))}</td>
        <td class="muted">${this.lastOf(p.num)}</td>
        <td><span class="pill" style="background:${p.enabled ? "#e7f6ee" : "#f1f4f7"};color:${p.enabled ? "#067647" : "#52606d"}">${this.t(p.enabled ? "active" : "disabled")}</span></td></tr>`;
    }).join("");
    return `<main>${this.renderAlerts()}
      <div class="row"><div class="row muted" style="gap:20px">
        <span><b style="font-size:20px;color:var(--primary-text-color)">${persons.length}</b> ${this.t("people")}</span>
        <span><b style="font-size:20px;color:var(--primary-text-color)">${nf}</b> ${this.t("fingerprints")}</span>
        <span><b style="font-size:20px;color:var(--primary-text-color)">${nc}</b> ${this.t("cards")}</span></div>
        <input id="search" type="search" placeholder="${this.t("search")}" value="${esc(this._s.search)}" style="margin-left:auto;width:260px" aria-label="${this.t("search")}">
        <button class="btn primary" data-act="new-person">${this.t("new_person")}</button></div>
      <div class="card tablewrap" style="padding:0"><table style="min-width:860px"><thead><tr><th>${this.t("person")}</th>
        <th>${this.plain() ? this.t("fingerprints_title") : this.t("categories_col")}</th><th>${this.t("card")}</th><th>${this.t("code")}</th>
        <th>${this.t("on_readers")}</th><th>${this.t("last_access")}</th><th>${this.t("access")}</th></tr></thead><tbody>${rows}</tbody></table></div>
      </main>`;
  }

  renderIdentify(m) {
    const r = m.id || {}, p = this.findPerson(m.person);
    const reader = this.readers().find((x) => x.entry_id === m.entry);
    const head = `<div class="row"><h2>${this.t("identify_title")}</h2><span class="muted" style="margin-left:auto">${reader ? `${esc(reader.name)} · ` : ""}${esc(p?.name || "")}${m.physical != null ? ` · <b>${esc(this.fingerName(m.physical))}</b>` : ""}</span></div>`;
    const spin = (txt) => `<div class="row"><span class="spin"></span>${txt}</div>`;
    const warn = (txt) => `<div class="row" style="color:#b42318">${txt}</div>`;
    let body = "", actions = `<button class="btn" data-act="close-modal">${this.t("cancel")}</button>`;
    switch (r.state) {
      case "reader": {
        const ok = (x) => x.algorithm && x.online && !x.busy;
        const first = this.readers().find(ok)?.entry_id;
        body = `<b style="font-weight:500">${this.t("reader_for_identify")}</b><div class="row">${this.readers().map((x) =>
          `<label class="chk" style="border:1px solid var(--zk-line);border-radius:10px;padding:6px 12px">
          <input type="radio" name="reader" value="${esc(x.entry_id)}" ${x.entry_id === first ? "checked" : ""} ${ok(x) ? "" : "disabled"}>${esc(x.name)}
          <span class="muted">${ok(x) ? "" : esc(this.t("reader_unavailable", { r: !x.algorithm ? this.t("no_fp") : !x.online ? this.t("offline") : x.busy }))}</span></label>`).join("")}</div>`;
        actions = `<button class="btn" data-act="close-modal">${this.t("cancel")}</button>
          <button class="btn primary" data-act="identify-start" data-i="${m.physical ?? ""}">${this.t("start")}</button>`;
        break;
      }
      case "starting": case "waiting": body = spin(this.t("identify_wait")); break;
      case "unknown": body = `${warn(this.t("identify_unknown"))}${spin(this.t("identify_wait"))}`; break;
      case "isolating": body = spin(this.t("identify_isolating", { u: r.user_id })); break;
      case "again": body = spin(this.t("identify_again")); break;
      case "notyet": body = `<div class="row muted">${this.t("identify_notyet")}</div>${spin(this.t("identify_again"))}`; break;
      case "other": body = `${warn(this.t("identify_other"))}${spin(this.t("identify_again"))}`; break;
      case "restoring": body = spin(this.t("identify_restoring")); break;
      case "found": {
        const name = r.found_name || (r.found_person != null ? this.t("person_no", { n: r.found_person }) : `UserID ${r.user_id}`);
        const current = r.current_physical != null ? this.fingerName(r.current_physical) : this.t("finger_unassigned");
        // 1) The finger must belong to the person being edited: otherwise say whose it is and stop.
        if (m.person != null && r.found_person !== m.person) {
          // finger_id null: refused at the first reading, before telling the fingers apart.
          body = warn(esc(r.finger_id == null ? this.t("identify_wrong_person_any", { name })
            : this.t("identify_wrong_person", { finger: current.toLowerCase(), name })));
          actions = `<button class="btn" data-act="identify-start" data-i="${m.physical ?? ""}" data-e="${esc(m.entry || "")}">${this.t("identify_next")}</button>
            <button class="btn primary" data-act="close-modal">${this.t("close")}</button>`;
          break;
        }
        // 2) Current assignment: physical finger + category.
        const cat = r.category_name || (r.digit != null ? this.catName(r.digit) : "—");
        // 3) On confirmation: same finger as now by default (else the finger clicked), can be changed.
        const def = r.current_physical ?? m.physical ?? null;
        body = `<div class="detail" style="margin:0;flex-direction:column;align-items:stretch">
          <b style="font-weight:500;color:#067647">✓ ${this.t("identify_found")}</b>
          <div class="mono">${esc(this.t("identify_found_of", { name, u: r.user_id, s: r.finger_id }))}</div>
          <div>${this.t("identify_current", { finger: esc(current) })}</div>
          ${this.plain() ? "" : `<div>${this.t("identify_category", { c: esc(cat) })}</div>
          <label class="field">${this.t("category")}<select id="idf-digit">${Object.keys(this.cats()).map((d) =>
            `<option value="${d}" ${Number(d) === r.digit ? "selected" : ""}>${esc(this.catName(d))}</option>`).join("")}</select></label>`}
          <label class="field">${this.t("on_hand")}<select id="idf-physical">
          <option value="" ${def == null ? "selected" : ""}>${this.t("not_placed")}</option>${FINGER_KEYS.map((_, i) =>
            `<option value="${i}" ${i === def ? "selected" : ""}>${esc(this.fingerName(i))}</option>`).join("")}</select></label></div>`;
        actions = `<button class="btn danger" data-act="identify-delete" style="margin-right:auto">${this.t("delete_fingerprint")}</button>
          <button class="btn" data-act="identify-start" data-i="" data-e="${esc(m.entry || "")}">${this.t("identify_next")}</button>
          <button class="btn primary" data-act="identify-confirm">${this.t("confirm")}</button>`;
        break;
      }
      case "timeout": body = warn(this.t("identify_timeout")); break;
      case "cancelled": body = warn(this.t("identify_cancelled")); break;
      default: body = warn(this.t("identify_error", { e: esc(r.error || r.state || "?") }));
    }
    if (["timeout", "cancelled", "error"].includes(r.state) || (!r.state)) {
      actions = `<button class="btn" data-act="identify-start" data-i="${m.physical ?? ""}" data-e="${esc(m.entry || "")}">${this.t("identify_next")}</button>
        <button class="btn primary" data-act="close-modal">${this.t("done")}</button>`;
    }
    return `${head}${body}<div class="muted">${this.t("identify_note")}</div><div class="actions">${actions}</div>`;
  }

  renderHand(from, to, label) {
    const cols = [];
    for (let i = from; i <= to; i++) cols.push(i);
    const s = this._s;
    const html = cols.map((i) => {
      const f = this.fingerAt(i), key = FINGER_KEYS[i];
      const sel = s.finger && f && s.finger.id === f.id;
      const offCat = f && (this.findPerson(s.person)?.categories_off || []).includes(f.digit);
      const style = `height:${FINGER_HEIGHT[key]}px;${f ? `background:${this.color(f.digit)}` : ""}${offCat ? ";opacity:.35" : ""}`;
      return `<div class="fcol"><div class="ftip"><button class="finger ${f ? "" : "free"} ${sel ? "sel" : ""}" data-act="finger" data-i="${i}" style="${style}"
        aria-label="${esc(this.fingerName(i))}">${f ? `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 11v4"/><path d="M8 15v-3a4 4 0 0 1 8 0v4"/><path d="M5 14v-2a7 7 0 0 1 14 0v5"/></svg>${this.sourceBadge(f)}` : "+"}</button></div>
        <span class="fname">${this.t("finger_" + key)}</span>${f && !this.plain() ? this.catPill(f.digit, this.catName(f.digit)) : ""}${f ? this.dots(f.status) : ""}</div>`;
    }).join("");
    return `<div class="hand"><div class="fingers">${html}</div><b class="muted">${label}</b></div>`;
  }

  /** Badge on a finger: the reader it was enrolled on (nothing when not known). */
  sourceBadge(f) {
    const names = [...new Set((f.sources || []).map((x) => x.kind === "usb" ? "USB" : x.name).filter(Boolean))].join(", ");
    return names ? `<span class="fsrc" title="${esc(`${this.t("enrolled_on")} : ${names}`)}">${esc(names)}</span>` : "";
  }
  /** "Enrolled on" line of the finger details, with the format when there are several. */
  sourceText(f) {
    const list = f.sources || [];
    return list.map((x) => (x.kind === "usb" ? this.t("source_usb") : x.name || this.t("source_unknown"))
      + (list.length > 1 ? ` (V${x.format})` : "")).join(", ");
  }

  /** Where a finger is, reader by reader. */
  fingerReaders(f) {
    return this.readers().map((r) => { const st = f.status?.[r.entry_id] || "none"; if (st === "none") return "";
      return `<div class="row" style="gap:8px"><span class="dot-s ${st}"></span><span style="flex:1">${esc(r.name)}${r.algorithm ? ` <span class="muted">(V${r.algorithm})</span>` : ""}</span><span class="muted">${this.t("st_" + st)}</span></div>`; }).join("");
  }

  renderPerson() {
    const s = this._s, p = this.findPerson(s.person);
    const cats = this.cats();
    const ids = p.categories.map((c) => c.user_id).join(", ");
    let detail = "";
    const sel = s.finger && p.fingers.find((x) => x.id === s.finger.id);
    if (sel) {
      const f = sel;
      detail = `<div class="detail" style="align-items:flex-start"><div style="flex:1 1 220px;display:flex;flex-direction:column;gap:6px">
          <b style="font-weight:500">${f.finger != null ? esc(this.fingerName(f.finger)) : this.t("finger_to_specify")}</b>
          <div class="muted">${this.t("formats")} : ${f.formats.map((v) => this.t("format_v", { v })).join(", ")}</div>
          <div class="muted">${this.t("enrolled_on")} : ${esc(this.sourceText(f))}</div>
          <div class="list" style="margin-top:4px">${this.fingerReaders(f)}</div></div>
        <div style="display:flex;flex-direction:column;gap:10px">
        <label class="field">${this.t("on_hand")}<select data-act="finger-place" data-fid="${f.id}">
          ${f.finger == null ? `<option value="">${this.t("not_placed")}</option>` : ""}${FINGER_KEYS.map((_, i) =>
            `<option value="${i}" ${i === f.finger ? "selected" : ""}>${esc(this.fingerName(i))}</option>`).join("")}</select></label>
        ${this.plain() ? "" : `<label class="field">${this.t("category")}<select data-act="finger-cat">${Object.keys(cats).map((d) =>
          `<option value="${d}" ${Number(d) === f.digit ? "selected" : ""}>${esc(cats[d].name)}</option>`).join("")}</select></label>`}
        ${f.finger != null ? `<button class="btn" data-act="finger-replace" data-fid="${f.id}">${this.t("replace_fingerprint")}</button>` : ""}
        <button class="btn danger" data-act="finger-delete" data-fid="${f.id}">${this.t("delete_fingerprint")}</button>
        ${f.formats.length > 1 ? f.formats.map((v) => `<button class="btn sm danger" data-act="finger-delete" data-fid="${f.id}" data-v="${v}">${this.t("delete_format", { v })}</button>`).join("") : ""}
        </div></div>`;
    }
    const unplaced = p.fingers.filter((f) => f.finger == null);
    const unplacedHtml = unplaced.length ? `<div class="detail" style="flex-direction:column;align-items:stretch"><b style="font-weight:500">${this.t("unplaced")}</b>
      <span class="muted">${this.t("unplaced_help")}</span>${unplaced.map((f) => `<div class="row">
        <a href="#" class="mono" style="flex:1 1 160px;color:inherit" data-act="finger-sel" data-fid="${f.id}">${this.t("finger_to_specify")}${f.fid != null ? ` · ${this.t("slot", { u: p.categories.find((c) => c.digit === f.digit)?.user_id ?? "", s: f.fid })}` : ""}</a>
        ${this.plain() ? "" : this.catPill(f.digit, this.catName(f.digit))}${this.dots(f.status)}
        <label class="row muted">${this.t("place_on")}<select data-act="finger-place" data-fid="${f.id}"><option value="">—</option>
          ${FINGER_KEYS.map((_, i) => `<option value="${i}" ${p.fingers.some((x) => x.finger === i) ? "disabled" : ""}>${esc(this.fingerName(i))}</option>`).join("")}</select></label>
        <button class="btn sm danger" data-act="finger-delete" data-fid="${f.id}">${this.t("delete")}</button></div>`).join("")}</div>` : "";
    const catRows = Object.keys(cats).map((d) => {
      const c = p.categories.find((x) => x.digit === Number(d));
      const uid = this.plain() ? p.num : p.num * 10 + Number(d);
      return { d: Number(d), c, uid };
    }).filter((r) => !this.plain() || r.d === 0);
    const maxCards = this.maxCards();
    const creds = catRows.map(({ d, c, uid }) => `<div style="display:flex;flex-direction:column;gap:8px">
      ${this.plain() ? "" : `<span>${this.catPill(d, `${this.catName(d)} · ${uid}`)}</span>`}
      ${this.cardSlots(c).map((k) => `<div class="cred"><span class="muted">${maxCards > 1 ? this.t("card_n", { n: k.slot + 1 }) : this.t("card")}</span><span class="row" style="gap:6px;min-width:0;flex-wrap:nowrap"><span class="mono val">${k.card ? "#" + k.card : this.t("none")}</span>${k.card ? this.dots(k.status) : ""}</span>
        <span class="btns"><button class="btn sm" data-act="learn-card" data-p="${p.num}" data-d="${d}" data-s="${k.slot}">${k.card ? this.t("replace") : this.t("learn_card")}</button>
        ${k.card ? `<button class="btn sm danger" data-act="card-remove" data-p="${p.num}" data-d="${d}" data-s="${k.slot}">${this.t("remove")}</button>` : ""}</span></div>`).join("")}
      <div class="cred"><span class="muted">${this.t("code")}</span><span class="val">${c?.has_code ? "•••• " + this.dots(c.code_status) : this.t("none")}</span>
        <span class="btns"><button class="btn sm" data-act="code-edit" data-p="${p.num}" data-d="${d}">${c?.has_code ? this.t("change") : this.t("set_code")}</button>
        ${c?.has_code ? `<button class="btn sm danger" data-act="code-remove" data-p="${p.num}" data-d="${d}">${this.t("remove")}</button>` : ""}</span></div></div>`).join("");
    const off = new Set(p.categories_off || []);
    const table = this.plain() ? "" : `<section class="card tablewrap"><h2>${this.t("categories_of")}</h2><p class="sub">${this.t("cat_active_help")}</p><table style="min-width:620px"><thead><tr>
      <th>${this.t("category")}</th><th>${this.t("user_id")}</th><th>${this.t("fingerprints_title")}</th><th>${this.t("card")}</th><th>${this.t("code")}</th><th>${this.t("relay")}</th><th>${this.t("on_readers")}</th><th>${this.t("cat_active")}</th></tr></thead><tbody>
      ${Object.keys(cats).map(Number).map((d) => { const c = p.categories.find((x) => x.digit === d);
        return `<tr class="${off.has(d) ? "off" : ""}"><td>${this.catPill(d, this.catName(d))}</td><td class="mono">${c ? c.user_id : "—"}</td><td>${p.fingers.filter((f) => f.digit === d).length}</td>
        <td>${this.cardCount(c) || this.t("none")}</td><td>${c?.has_code ? this.t("yes") : this.t("none")}</td>
        <td>${cats[String(d)]?.relay ? this.t("relay_yes") : this.t("relay_no")}</td><td>${c ? this.dots(c.status) : ""}</td>
        <td><label class="chk"><input type="checkbox" data-act="toggle-cat" data-p="${p.num}" data-d="${d}" ${off.has(d) ? "" : "checked"} ${p.enabled ? "" : "disabled"}></label></td></tr>`; }).join("")}</tbody></table></section>`;
    const people = Object.keys(this._hass.states).filter((e) => e.startsWith("person.")).sort();
    const recent = this._s.history.filter((h) => (h.person || h.probable_person) === p.num).slice(0, 8);
    const phones = this.phonesOf(p.num);
    return `<main>
      <div class="row"><a href="#" data-act="back" style="color:var(--zk-accent);text-decoration:none">${this.t("back")}</a>
        <span class="avatar" style="background:${this.color(p.num)};width:46px;height:46px;font-size:19px">${esc((p.name || "?")[0].toUpperCase())}</span>
        <div><h2 style="margin:0;font-size:22px;font-weight:500">${esc(p.name || this.t("person_no", { n: p.num }))}</h2><div class="muted">${this.t("person_no", { n: p.num })} · ${this.dots(this.personStatus(p))}</div></div>
        <div class="row" style="margin-left:auto;gap:6px 20px">
        ${this.roleReaders().length ? `<label class="chk" style="font-weight:500" title="${esc(this.t("admin_help"))}"><input type="checkbox" data-act="toggle-admin" data-p="${p.num}" ${p.admin ? "checked" : ""}>${esc(this.t("admin_of", { r: this.roleReaders().map((r) => r.name).join(", ") }))}</label>` : ""}
        <label class="chk" style="font-weight:500"><input type="checkbox" data-act="toggle-person" data-p="${p.num}" ${p.enabled ? "checked" : ""}>${this.t("access_enabled")}</label></div></div>
      <div class="cols"><div class="grow">
        <section class="card"><div class="row"><h2 style="margin:0">${this.t("fingerprints_title")}</h2>
          <button class="btn sm" style="margin-left:auto" data-act="identify-start">${this.t("identify")}</button></div><p class="sub">${this.t("fingers_help")}</p>
          <div class="hands">${this.renderHand(0, 4, this.t("left_hand"))}<div class="hand-sep" aria-hidden="true"></div>${this.renderHand(5, 9, this.t("right_hand"))}</div>${detail}${unplacedHtml}</section>
        ${table}</div>
      <div class="side">
        <section class="card"><h2>${this.t("identity")}</h2><div style="display:flex;flex-direction:column;gap:12px">
          <label class="field">${this.t("name")}<input id="id-name" maxlength="24" value="${esc(p.name)}"></label>
          <label class="field">${this.t("person_number")}<input value="${p.num}" readonly></label>
          <label class="field">${this.t("ha_person")}<select id="id-ha"><option value="">${this.t("no_ha_person")}</option>
            ${people.map((e) => `<option value="${e}" ${e === p.ha_person ? "selected" : ""}>${esc(this._hass.states[e].attributes.friendly_name || e)}</option>`).join("")}</select></label>
          <div class="actions"><button class="btn primary" data-act="save-identity">${this.t("save")}</button></div></div></section>
        <section class="card"><h2>${this.t("creds_title")}</h2><p class="sub">${this.t("creds_help", { n: maxCards })}</p>${maxCards > 1 ? `<p class="sub">${this.t("creds_help_extra")}</p>` : ""}<div class="list">${creds}</div></section>
        <section class="card"><h2>${this.t("phones")}</h2><p class="sub">${this.t("phones_help")}</p><div class="list">${phones.map((ph) => `
          <div style="display:flex;flex-direction:column;gap:8px"><div class="row"><b style="font-weight:500;flex:1">${esc(ph.name)}</b>
            <label class="chk"><input type="checkbox" data-act="phone-enabled" data-dev="${esc(ph.device_id)}" ${ph.enabled !== false ? "checked" : ""}>${this.t("enabled_lbl")}</label></div>
            <div class="row">${this.plain() ? "" : `<select data-act="phone-digit" data-dev="${esc(ph.device_id)}" aria-label="${this.t("category")}">${Object.keys(cats).map((d) =>
              `<option value="${d}" ${Number(d) === ph.digit ? "selected" : ""}>${esc(cats[d].name)}</option>`).join("")}</select>`}
              <button class="btn sm danger" data-act="phone-remove" data-dev="${esc(ph.device_id)}" data-name="${esc(ph.name)}">${this.t("remove")}</button></div></div>`).join("")
          || `<div class="muted">${this.t("no_phone")}</div>`}</div>
          <div class="actions" style="justify-content:flex-start;margin-top:10px"><button class="btn" data-act="pair-open">${this.t("pair_phone")}</button></div></section>
      </div></div>
      <div class="cols"><section class="card grow" style="display:block"><h2>${this.t("recent")}</h2><div class="list">${recent.map((h) =>
        `<div class="row"><span class="muted" style="width:150px">${this.fmtTime(h.time)}</span><span style="flex:1">${h.reader && this.readers().length > 1 ? esc(h.reader) + " · " : ""}${esc((h.category || h.event_name) + this.probable(h))} · ${this.t("method_" + h.method)}</span>
          <b style="font-weight:500">${this.t("res_" + h.result)}</b></div>`).join("") || `<div class="muted">${this.t("never")}</div>`}</div></section>
        <section class="card side" style="display:block;border-color:color-mix(in srgb, #b42318 35%, transparent)"><h2 style="color:var(--error-color,#b42318)">${this.t("delete_person")}</h2>
          <p class="sub">${this.t("delete_person_help", { ids: ids })}</p>
          <button class="btn danger" data-act="delete-person">${this.t("delete_person_btn", { name: esc(p.name || p.num) })}</button></section></div>
    </main>`;
  }

  renderAssign() {
    const q = this._s.ref?.quarantine || [];
    const rows = q.map((x) => {
      const what = x.kind === "finger" ? `${this.t("kind_finger")}${x.algorithm ? ` · V${x.algorithm}` : ""}`
        : x.kind === "card" ? `${this.t("kind_card")} <span class="mono">#${esc(x.card)}</span>` : `${this.t("kind_code")} ••••`;
      const when = x.when ? this.fmtTime(new Date(x.when * 1000).toISOString()) : "";
      return `<div class="row"><div style="flex:1 1 260px"><b style="font-weight:500">${what}</b>${x.name ? ` <span class="muted">(${esc(x.name)})</span>` : ""}
        <div class="muted">${esc(this.t("found_on", { r: x.device_name || "?", u: x.user_id ?? "?", t: when }))}</div></div>
        <button class="btn danger" data-act="q-delete" data-q="${esc(x.id)}">${this.t("delete")}</button>
        <button class="btn primary" data-act="assign" data-q="${esc(x.id)}">${this.t("assign_to")}</button></div>`;
    }).join("");
    return `<main><section class="card"><h2>${this.t("to_assign_title")}</h2><p class="sub">${this.t("to_assign_help")}</p>
      <div class="list">${rows || `<div class="muted">${this.t("nothing_to_assign")}</div>`}</div></section></main>`;
  }

  renderActivity() {
    const s = this._s;
    const f = s.filter;
    const multi = s.devices.length > 1;
    const ofReader = s.history.filter((h) => !multi || s.readerFilter === "all" || h.entry_id === s.readerFilter);
    // The person filter goes by name: the same person has a number of her own on each reader.
    const names = [...new Set([...this.persons().map((p) => p.name), ...ofReader.map((h) => h.person_name)].filter(Boolean))].sort();
    const items = ofReader.filter((h) => (f === "all" || (f === "open" && h.result === "granted") || (f === "actions" && h.result === "action")
      || (f === "denied" && h.result === "denied")) && (!s.personFilter || (h.person_name || h.probable_name) === s.personFilter));
    const style = { granted: ["#e7f6ee", "#067647", "✓"], action: ["#e8eefc", "#1e40af", "★"], denied: ["#fdecea", "#b42318", "✕"], other: ["#f1f4f7", "#52606d", "↗"] };
    const rows = items.slice(0, 300).map((h) => {
      const [bg, fg, icon] = style[h.result] || style.other;
      const who = h.person_name || (h.user_id ? (h.person ? this.t("person_no", { n: h.person }) : this.t("unknown_user", { u: h.user_id }))
        : h.card ? this.t("unknown_card") : h.event_name);
      const parts = [h.category, this.t("method_" + h.method), h.phone, h.card && !h.person ? `#${h.card}` : null,
        h.gesture === "double" ? this.t("second_presentation") : null,
        (h.result === "denied" || h.result === "other") && h.event_name !== who ? h.event_name : null].filter(Boolean);
      const canAssign = h.card && !h.person && h.result === "denied" && this.mine(h);
      return `<div class="ev"><span class="muted" style="width:120px;font-size:13px">${this.fmtTime(h.time)}</span>
        <span class="dot" style="background:${bg};color:${fg}">${icon}</span>
        <div style="flex:1"><div style="font-weight:500">${esc(this.who(h, who) + this.probable(h))}</div><div class="muted">${esc(parts.join(" · "))}</div></div>
        <span class="pill" style="background:${bg};color:${fg}">${esc(h.result === "action" ? (h.category || this.t("res_action")) : this.t("res_" + h.result))}</span>
        ${canAssign ? `<button class="btn" data-act="learn-card" data-card="${h.card}">${this.t("assign_card")}</button>` : ""}</div>`;
    }).join("");
    const chips = ["all", "open", "actions", "denied"].map((k) =>
      `<button class="chip ${f === k ? "on" : ""}" data-act="filter" data-f="${k}">${this.t("filter_" + k)}</button>`).join("");
    const readerSel = multi ? `<label class="row muted" style="margin-left:auto">${this.t("reader")}
      <select id="reader-filter"><option value="all">${this.t("all_readers")}</option>${s.devices.map((d) =>
        `<option value="${d.entry_id}" ${d.entry_id === s.readerFilter ? "selected" : ""}>${esc(d.title)}</option>`).join("")}</select></label>` : "";
    return `<main><div class="row">${chips}${readerSel}<label class="row muted" style="${multi ? "" : "margin-left:auto"}">${this.t("person")}
      <select id="person-filter"><option value="">${this.t("everyone")}</option>${names.map((n) =>
        `<option value="${esc(n)}" ${n === s.personFilter ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
      <span class="pill" style="background:#e7f6ee;color:#067647">● ${this.t("live")}</span></div>
      ${this.renderFingerStats(multi && s.readerFilter !== "all" ? s.readerFilter : null)}
      <div class="card tablewrap" style="padding:0">${rows || `<div class="ev muted">${this.t("never")}</div>`}</div></main>`;
  }

  /** Share of the fingers not recognised over 7 days (one reader, or all): overall, then per person. */
  renderFingerStats(entryId) {
    const stats = (this._s.fingerStats || []).filter((r) => !entryId || r.entry_id === entryId);
    if (!stats.length) return "";
    const sum = (k) => stats.reduce((n, r) => n + r[k], 0);
    const pct = (f, n) => (f / n).toLocaleString(this._hass?.locale?.language || undefined, { style: "percent", maximumFractionDigits: 0 });
    const total = sum("total"), failed = sum("failed"), lost = sum("unattributed");
    // By name: the same person can have a number of her own on each reader.
    const people = new Map();
    for (const p of stats.flatMap((r) => r.persons)) {
      const name = p.name || this.t("person_no", { n: p.person });
      const x = people.get(name) || { name, total: 0, failed: 0 };
      x.total += p.total; x.failed += p.failed; people.set(name, x);
    }
    const list = [...people.values()].sort((a, b) => b.failed / b.total - a.failed / a.total || b.total - a.total || a.name.localeCompare(b.name));
    // A busy reader's log can be shorter than 7 days: the title then says since when.
    const since = stats.map((r) => r.since).filter(Boolean).sort().pop();
    const title = since ? this.t("fs_since", { t: this.fmtTime(since) }) : this.t("fs_title");
    const detail = (f, n) => this.t("fs_detail", { f, n });
    return `<section class="card" id="finger-stats"><h2>${esc(title)}</h2><p class="sub">${esc(this.t("fs_help"))}</p>
      ${total ? `<div class="row" style="align-items:stretch;gap:10px">
        <div class="stat"><span class="muted">${this.t("everyone")}</span><b style="font-size:24px">${pct(failed, total)}</b>
          <span class="muted">${detail(failed, total)}${lost ? ` · ${this.t("fs_unattributed", { n: lost })}` : ""}</span></div>
        ${list.map((p) => `<div class="stat"><span class="muted">${esc(p.name)}</span><b>${pct(p.failed, p.total)}</b>
          <span class="muted">${detail(p.failed, p.total)}</span></div>`).join("")}</div>` : `<div class="muted">${this.t("fs_none")}</div>`}</section>`;
  }

  renderDoor() {
    const st = this._s.state, door = this._s.door, ds = door?.settings || {};
    const n = this._s.doorNo || 1, doors = st?.device?.doors || 1;
    const status = st?.door_status?.find((x) => x.door === n);
    const picker = doors > 1 ? `<div class="row" role="group" aria-label="${this.t("doors")}" style="margin-bottom:16px">${Array.from({ length: doors }, (_, i) => i + 1).map((i) =>
      `<button class="chip ${i === n ? "on" : ""}" data-act="door-pick" data-door="${i}" aria-pressed="${i === n}">${this.t("door_lbl")} ${i}</button>`).join("")}</div>` : "";
    const sensor = !status || status.open == null ? this.t("not_wired") : this.t(status.open ? "open_state" : "closed_state");
    const num = (k, label) => `<label class="field">${label}<input id="ds-${k}" type="number" min="0" max="255" value="${ds[k] ?? ""}"></label>`;
    return `${picker}<div class="cols"><div class="grow">
      <section class="card"><h2>${this.t("door_n", { n })}</h2>
        <div class="row" style="margin-bottom:16px"><div class="stat"><span class="muted">${this.t("door_sensor")}</span><b>${sensor}</b></div>
          <div class="stat"><span class="muted">${this.t("alarm")}</span><b>${status?.alarm ? this.t("alarm_on") : this.t("alarm_none")}</b></div></div>
        <div class="row"><label class="field">${this.t("open_for")}<select id="open-for">${[3, 5, 10, 30].map((n) => `<option value="${n}" ${n === 5 ? "selected" : ""}>${n} s</option>`).join("")}</select></label>
          <button class="btn primary" style="align-self:flex-end" data-act="door-ctl" data-a="open">${this.t("open_door")}</button>
          <button class="btn" style="align-self:flex-end" data-act="door-ctl" data-a="hold">${this.t("hold_open")}</button>
          <button class="btn" style="align-self:flex-end" data-act="door-ctl" data-a="close">${this.t("close_door")}</button></div>
        <p class="sub" style="margin:14px 0 0">${this.t("remote_note")}</p></section>
      <section class="card"><h2>${this.t("door_settings")} <span class="muted" style="font-weight:400">${this.t("written_device")}</span></h2>
        ${door ? `<div class="grid">${num("relay_seconds", this.t("relay_seconds"))}
          <label class="field">${this.t("sensor_type")}<select id="ds-sensor_type">${[0, 1, 2].map((n) => `<option value="${n}" ${ds.sensor_type === n ? "selected" : ""}>${this.t("sensor_" + n)}</option>`).join("")}</select></label>
          ${num("alarm_delay", this.t("alarm_delay"))}${num("verify_mode", this.t("verify_mode"))}${num("free_passage_timezone", this.t("free_passage"))}
          <label class="chk" style="align-self:end"><input type="checkbox" id="ds-close_and_lock" ${ds.close_and_lock ? "checked" : ""}>${this.t("close_and_lock")}</label></div>
          <div class="actions" style="margin-top:14px"><button class="btn primary" data-act="door-save">${this.t("save_device")}</button></div>`
        : `<p class="muted">${this.t("loading")}</p>`}</section></div>
      <div class="side">
        <section class="card"><h2>${this.t("alarm")}</h2><p class="sub">${this.t("cancel_alarm_help")}</p>
          <button class="btn" data-act="door-ctl" data-a="cancel_alarm">${this.t("cancel_alarm")}</button></section>
      </div></div>`;
  }

  renderSettings() {
    const st = this._s.state, ref = this._s.ref, cats = this.cats();
    const users = {};
    for (const p of this.persons()) for (const c of p.categories) (users[c.digit] ||= []).push(p.name || p.num);
    const rows = [];
    for (let d = 0; d <= 9; d++) {
      const c = cats[String(d)];
      const typeSel = d === 0 ? `${this.t("type_open")} <span class="muted">${this.t("fixed")}</span>`
        : `<select id="ct-type-${d}" aria-label="${this.t("type")} ${d}"><option value="">${this.t("unused")}</option>${CATEGORY_TYPES.filter((x) => x !== "open").map((x) =>
          `<option value="${x}" ${c?.type === x ? "selected" : ""}>${this.t("type_" + x)}</option>`).join("")}</select>`;
      const secondSel = `<select id="ct-second-${d}" aria-label="${this.t("second_pres")} ${d}"><option value="">${this.t("none")}</option>${Object.keys(cats).filter((x) => x !== String(d)).map((x) =>
        `<option value="${x}" ${c?.second === Number(x) ? "selected" : ""}>${esc(cats[x].name)}</option>`).join("")}</select>`;
      const others = Object.keys(cats).filter((x) => x !== String(d) && cats[x].type !== "toggle");
      const tsel = (key) => `<select id="ct-${key}-${d}" aria-label="${this.t("toggle_" + key)} ${d}">${others.map((x) =>
        `<option value="${x}" ${c?.[key] === Number(x) ? "selected" : ""}>${esc(cats[x].name)}</option>`).join("")}</select>`;
      const toggleRow = d === 0 ? "" : `<tr id="ct-toggle-${d}" ${c?.type === "toggle" ? "" : "hidden"}><td></td><td colspan="5"><div class="row">
        <label class="row muted">${this.t("toggle_entity")}<input id="ct-entity-${d}" list="zk-entities" value="${esc(c?.entity_id || "")}" style="width:240px"></label>
        <label class="row muted">${this.t("toggle_on")}${tsel("on")}</label><label class="row muted">${this.t("toggle_off")}${tsel("off")}</label></div></td></tr>`;
      rows.push(`<tr><td class="mono" style="font-weight:700;font-size:16px">${d}</td><td>${typeSel}</td>
        <td><input id="ct-name-${d}" value="${esc(c?.name || "")}" maxlength="32" style="width:150px" aria-label="${this.t("display_name")} ${d}"></td>
        <td><input type="checkbox" id="ct-relay-${d}" ${c?.relay ? "checked" : ""} aria-label="${this.t("relay")} ${d}"></td>
        <td>${secondSel}</td><td class="muted" style="min-width:140px">${(users[d] || []).map((n) => `<span style="white-space:nowrap">${esc(n)}</span>`).join(", ")}</td></tr>${toggleRow}`);
    }
    return `<main><div class="cols"><div class="grow">
      <section class="card tablewrap"><h2>${this.t("action_categories")}</h2><p class="sub">${this.t("categories_help")}</p><p class="sub">${this.t("second_help")}</p><p class="sub">${this.t("toggle_help")}</p><p class="sub">${this.t("relay_help")}</p>
        <datalist id="zk-entities">${Object.keys(this._hass.states).filter((e) => /^(alarm_control_panel|lock|input_boolean|switch|cover|binary_sensor)\./.test(e)).sort().map((e) => `<option value="${e}">`).join("")}</datalist>
        <div class="row" style="margin-bottom:12px"><label class="field" style="flex:1 1 320px">${this.t("numbering")}<select id="numbering" ${this.persons().length ? "disabled" : ""} title="${esc(this.t("numbering_locked"))}">
          <option value="category" ${!this.plain() ? "selected" : ""}>${this.t("numbering_category")}</option>
          <option value="plain" ${this.plain() ? "selected" : ""}>${this.t("numbering_plain")}</option></select></label>
          <label class="field">${this.t("within")}<input id="second-window" type="number" min="1" max="10" step="0.5" value="${this._s.ref?.settings?.second_window ?? 5}" style="width:110px"></label></div>
        ${this.plain() ? "" : `<table style="min-width:680px"><thead><tr><th>${this.t("digit")}</th><th>${this.t("type")}</th><th>${this.t("display_name")}</th>
          <th>${this.t("relay")}</th><th>${this.t("second_pres")}</th><th>${this.t("used_by")}</th></tr></thead><tbody>${rows.join("")}</tbody></table>`}
        <div class="actions" style="margin-top:12px"><button class="btn primary" data-act="cats-save">${this.t("save")}</button></div></section>
      </div>
      <div class="side"><section class="card"><h2>${this.t("install_settings")}</h2><p class="sub">${this.t("install_help")}</p>
        <label class="field" style="margin-bottom:12px">${this.t("panel_title")}<input id="panel-title" maxlength="40" placeholder="${esc(this.t("title"))}" value="${esc(ref?.settings?.panel_title || "")}"></label>
        <label class="chk"><input type="checkbox" id="notify-keypad" ${ref?.settings?.notify_keypad !== false ? "checked" : ""}>${this.t("notify_assign")}</label>
        <p class="sub" style="margin:12px 0 0">${this.t("autosave")}</p></section></div></div></main>`;
  }

  renderDevices() {
    const s = this._s, st = s.state, bk = st?.settings?.backup || {};
    const cards = this.readers().map((r) => {
      const g = Object.entries(r.gaps || {}).filter(([k, v]) => k !== "total" && v).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(", ");
      const color = !r.online ? "#b42318" : r.state === "aligned" ? "#067647" : "#52606d";
      const label = !r.online ? this.t("offline") : this.t("st_" + (r.state === "aligned" ? "ok" : r.state));
      return `<div class="row" style="align-items:flex-start"><div style="flex:1 1 260px">
          <a href="#" data-act="device" data-e="${esc(r.entry_id)}" style="color:inherit;font-weight:${r.entry_id === s.entryId ? 700 : 500}">${esc(r.name)}</a>
          <div class="muted">${this.t("algorithm")} : ${r.algorithm ? this.t("format_v", { v: r.algorithm }) : this.t("no_fp")}${r.checked ? ` · ${this.t("last_check", { t: this.fmtTime(new Date(r.checked * 1000).toISOString()) })}` : ""}</div>
          ${r.state !== "aligned" && g ? `<div class="muted">${esc(this.t("gaps", { g }))}</div>` : ""}
          ${r.divergence?.length ? `<div class="muted">${esc(this.t("divergence", { d: r.divergence.join("; ") }))}</div>` : ""}
          ${r.error ? `<div class="muted" style="color:#b42318">${esc(r.error)}</div>` : ""}</div>
        <span class="pill" style="color:${color};background:${color}1a">● ${esc(label)}</span>
        ${r.state !== "aligned" ? `<button class="btn primary" data-act="align" data-e="${esc(r.entry_id)}" ${r.online ? "" : "disabled"}>${this.t("align")}</button>` : ""}</div>`;
    }).join("");
    const backups = this._s.backups.map((b) => `<div class="row"><div style="flex:1 1 240px"><b style="font-weight:500">${this.fmtTime(b.created)}</b>
      <div class="muted">${esc(b.reason)} · ${b.users} UserID · ${b.fingerprints} ${this.t("fingerprints")}</div></div>
      <button class="btn" data-act="backup-download" data-n="${esc(b.name)}">${this.t("download")}</button>
      <button class="btn" data-act="backup-restore" data-n="${esc(b.name)}">${this.t("restore")}</button></div>`).join("");
    return `<main><section class="card"><h2>${this.t("devices_title")}</h2><div class="list">${cards}</div></section>
      <h2 style="margin:8px 0 0;font-size:18px;font-weight:500">${esc(st?.device?.title || "")}</h2>
      ${this.renderDoor()}
      <div class="cols"><div class="grow">
      <section class="card"><h2>${this.t("backups")}</h2><p class="sub">${this.t("backups_help")}</p><p class="sub">${this.t("ref_backups")}</p>
        <div class="row" style="margin-bottom:10px"><label class="chk"><input type="checkbox" id="bk-change" ${bk.on_change !== false ? "checked" : ""}>${this.t("on_change")}</label>
          <label class="chk"><input type="checkbox" id="bk-nightly" ${bk.nightly !== false ? "checked" : ""}>${this.t("nightly")}</label>
          <label class="row muted">${this.t("keep")}<input id="bk-keep" type="number" min="1" max="500" value="${bk.keep ?? 30}" style="width:80px"></label>
          <button class="btn primary" style="margin-left:auto" data-act="backup-now">${this.t("backup_now")}</button></div>
        <div class="list">${backups}</div>
        <div class="actions" style="justify-content:flex-start;margin-top:10px"><button class="btn" data-act="backup-import">${this.t("import_file")}</button></div></section>
        <section class="card">${this.renderResponseChart()}</section></div>
      <div class="side"><section class="card"><h2>${this.t("device_settings")}</h2>
        <label class="field">${this.t("poll_interval")}<input id="poll-interval" type="number" min="0.3" max="3" step="0.1" value="${st?.settings?.poll_interval ?? 1}" style="width:100px"></label>
        <span class="muted">${this.t("poll_help")}</span>
        <hr style="border:0;border-top:3px solid color-mix(in srgb, var(--zk-muted) 55%, transparent);margin:26px 0 18px">
        <h3 style="margin:0 0 10px;font-size:16px;font-weight:500">${this.t("maintenance")}</h3>
        <label class="chk"><input type="checkbox" id="mt-nightly" ${st?.settings?.maintenance?.nightly_restart !== false ? "checked" : ""}>${this.t("nightly_restart")}</label>
        <label class="chk" style="margin-top:6px"><input type="checkbox" id="mt-slow" ${st?.settings?.maintenance?.slow_restart !== false ? "checked" : ""}>${this.t("slow_restart")}</label>
        <div class="muted" style="margin-top:8px">${this.t("response_time")} : ${st?.response_time != null ? Number(st.response_time).toFixed(3) + " s" : this.t("not_measured")}
          ${st?.last_restart ? ` · ${this.t("last_restart", { t: esc(this.fmtTime(st.last_restart.time)), r: esc(this.t("restart_" + st.last_restart.reason)) })}` : ""}</div>
        <div class="row" style="margin-top:8px"><button class="btn sm" data-act="measure-response">${this.t("measure_now")}</button>
          <button class="btn sm danger" data-act="device-restart">${this.t("restart_device")}</button></div>
        <p class="sub" style="margin:12px 0 0">${this.t("autosave")}</p></section>
        <section class="card"><h2>${this.t("clock")}</h2><div style="font-size:24px;font-weight:500">${this._s.door?.device_time ? this.fmtTime(this._s.door.device_time) : "—"}</div>
          ${st?.clock_offset != null ? `<div class="muted">${this.t("clock_offset", { s: st.clock_offset })}</div>` : ""}
          <div class="actions" style="justify-content:flex-start;margin-top:12px"><button class="btn" data-act="clock-sync">${this.t("sync_now")}</button></div></section>
        <section class="card"><h2>${this.t("device_info")}</h2><div class="list">
          <div class="row"><span class="muted" style="width:110px">${this.t("model")}</span>${esc(st?.device?.machine_type ?? "—")}</div>
          <div class="row"><span class="muted" style="width:110px">${this.t("firmware")}</span>${esc(st?.device?.firmware ?? "—")}</div>
          <div class="row"><span class="muted" style="width:110px">${this.t("doors")}</span>${esc(st?.device?.doors ?? "—")}</div>
          <div class="row"><span class="muted" style="width:110px">Serial</span><span class="mono">${esc(st?.device?.serial ?? "—")}</span></div></div></section>
        <section class="card"><h2>${this.t("tags")}</h2><p class="sub">${this.t("tags_help")}</p>
        ${(this._s.haTags || []).length ? `<div class="list">${this._s.haTags.map((tg, i) => {
          const conf = (st?.tags || {})[tg.id];
          return `<div class="row"><label class="chk" style="flex:1"><input type="checkbox" data-tag="${esc(tg.id)}" data-idx="${i}" ${conf ? "checked" : ""}>${this.t("nfc_tag", { n: esc(tg.name || tg.id) })}</label>
            ${(st?.device?.doors || 1) > 1 ? `<label class="row muted">${this.t("door_lbl")}<input id="tag-door-${i}" type="number" min="1" max="${st.device.doors}" value="${conf?.door ?? 1}" style="width:64px"></label>` : ""}</div>`; }).join("")}</div>
          <div class="actions" style="margin-top:10px"><button class="btn primary" data-act="tags-save">${this.t("save")}</button></div>`
          : `<p class="muted">${this.t("no_tags")}</p>`}</section>
</div>
      </div></main>`;
  }

  renderModal() {
    const m = this._s.modal;
    if (!m) return "";
    let inner = "";
    const cats = this.cats();
    if (m.kind === "confirm") {
      inner = `<p>${m.text}</p><div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button>
        <button class="btn danger" data-act="confirm-ok">${m.ok || this.t("delete")}</button></div>`;
    } else if (m.kind === "person") {
      inner = `<h2>${this.t("new_person_title")}</h2><label class="field">${this.t("name")}<input id="np-name" maxlength="24"></label>
        <label class="field">${this.t("number_auto")}<input id="np-num" type="number" min="1" max="99"></label>
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="save-new-person">${this.t("save")}</button></div>`;
    } else if (m.kind === "enroll") {
      const p = this.findPerson(m.person);
      const head = `<div class="row"><h2>${this.t(m.replace ? "replace_fingerprint" : "add_fingerprint")}</h2><span class="muted" style="margin-left:auto">${esc(p?.name || "")} · <b>${esc(this.fingerName(m.physical))}</b></span></div>`;
      if (m.step === "choose") {
        const opts = this.plain() ? `<input type="hidden" name="cat" value="0">` : Object.keys(cats).map((d) =>
          `<label class="chk" style="border:1px solid var(--zk-line);border-radius:10px;padding:6px 12px"><input type="radio" name="cat" value="${d}" ${d === String(m.cat ?? "0") ? "checked" : ""}>${esc(cats[d].name)}</label>`).join("");
        const usable = (r) => r.algorithm && r.online && r.state === "aligned" && !r.busy;
        const readers = this.readers().map((r) => `<label class="chk" style="border:1px solid var(--zk-line);border-radius:10px;padding:6px 12px">
          <input type="radio" name="reader" value="${esc(r.entry_id)}" ${r.entry_id === m.reader ? "checked" : ""} ${usable(r) ? "" : "disabled"}>${esc(r.name)}
          <span class="muted">${r.algorithm ? `V${r.algorithm}` : ""}${usable(r) ? "" : " · " + esc(this.t("reader_unavailable", { r: !r.algorithm ? this.t("no_fp") : !r.online ? this.t("offline") : r.busy || this.t("st_" + r.state) }))}</span></label>`).join("");
        const onUsb = m.reader === "usb";
        const a = m.agent, ast = this.agentState(a), aOk = ast === "ready";
        const starting = ast === "absent" && m.autoStart && Date.now() - m.autoStart < 20000;
        const aText = !ast ? this.t("usb_checking") : starting ? this.t("usb_starting") : aOk ? this.t("usb_ready") : this.t({ absent: "usb_st_absent", old: "usb_st_old",
          unpaired: "usb_st_unpaired", driver: "usb_st_driver", noreader: "usb_st_noreader" }[ast]);
        const usb = `<label class="chk" style="border:1px solid var(--zk-line);border-radius:10px;padding:6px 12px">
          <input type="radio" name="reader" value="usb" ${onUsb ? "checked" : ""}>${this.t("usb_reader")}
          ${onUsb ? `<span class="muted" style="color:${aOk ? "#067647" : "inherit"}">${aText}</span>` : ""}</label>`;
        const usbHelp = onUsb ? this.renderUsbGuide(m) : "";
        const replaceHelp = m.replace ? `<div class="muted">${this.t(this.heldOnReader(m) ? "replace_help_reader" : "replace_help")}${m.replace.formats.length > 1 ? ` ${this.t("replace_formats")}` : ""}</div>` : "";
        inner = `${head}${replaceHelp}<b style="font-weight:500">${this.t("reader_for_enroll")}</b><div class="row">${readers}${usb}</div>${usbHelp}
          ${this.plain() ? opts : `<b style="font-weight:500">${this.t("category_of_finger")}</b><div class="row">${opts}</div>`}
          <div class="actions">${m.replace ? "" : `<button class="btn" data-act="identify-start" data-i="${m.physical}" style="margin-right:auto">${this.t("identify_existing")}</button>`}
          <button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="enroll-start" ${onUsb && !aOk ? "disabled" : ""}>${this.t("start")}</button></div>`;
      } else if (["usb", "usb_saving", "usb_end"].includes(m.step)) {
        const end = m.step === "usb_end";
        inner = `${head}${this.renderUsb(m)}<div class="actions">${end ? `<button class="btn" data-act="usb-retry">${this.t("usb_retry")}</button>` : ""}
          <button class="btn" data-act="enroll-cancel" ${m.step === "usb_saving" ? "disabled" : ""}>${this.t("cancel")}</button></div>`;
      } else if (m.usbMode) {
        // USB reader: the fingerprint is in Home Assistant, the readers are written from it.
        const f = this.enrolledFinger(m);
        if (f && Object.values(f.status || {}).every((st) => ["ok", "missing_format", "none", "isolated", "new"].includes(st))) m.step = "done";
        const list = f ? `<div class="list">${this.fingerReaders(f)}</div>` : "";
        const status = m.step === "error" ? `<div class="row" style="color:#b42318">${this.t("usb_err_import", { e: esc(m.error || "") })}</div>`
          : m.step === "spread" ? `<div class="row"><span class="spin"></span>${this.t("enroll_spread")}</div>${list}`
          : `<div class="row" style="color:#067647;font-weight:500">✓ ${this.t("enroll_spread_done")}</div>${list}`;
        inner = `${head}${status}<div class="actions">${m.step === "error" ? `<button class="btn" data-act="usb-retry">${this.t("usb_retry")}</button>` : ""}
          <button class="btn ${m.step === "error" ? "" : "primary"}" data-act="enroll-cancel">${m.step === "error" ? this.t("cancel") : this.t("done")}</button></div>`;
      } else {
        const digits = String(m.user_id).split("").map((c) => `<span class="key big">${c}</span>`).join("");
        const cat = cats[String(m.digit)];
        const seen = m.step === "wait" && m.temp != null && this._s.state?.enrollment?.seen;
        const f = this.enrolledFinger(m);
        const spreadDone = f && Object.values(f.status || {}).every((st) => ["ok", "missing_format", "none", "isolated", "new"].includes(st));
        if (spreadDone) m.step = "done";
        const status = (m.step === "wait" && m.preparing ? `<div class="row"><span class="spin"></span>${m.replace ? this.t("replace_preparing") : this.t("enroll_preparing", { u: m.user_id })}</div>`
          : m.step === "error" && m.prepError ? `<div class="row" style="color:#b42318">${this.t("enroll_prep_error", { e: esc(m.error || "") })}</div>`
          : m.step === "wait" ? `<div class="row"><span class="spin"></span>${seen ? this.t("push_moving", { t: m.temp }) : this.t("waiting")}</div>`
          : m.step === "spread" ? `<div class="row"><span class="spin"></span>${this.t("enroll_spread")}</div>${f ? `<div class="list">${this.fingerReaders(f)}</div>` : ""}`
          : m.step === "done" ? `<div class="row" style="color:#067647;font-weight:500">✓ ${this.t("enroll_spread_done")}</div>${f ? `<div class="list">${this.fingerReaders(f)}</div>` : ""}`
          : m.step === "error" ? `<div class="row" style="color:#b42318">${this.t("enroll_error", { e: esc(m.error || "") })}</div>`
          : `<div class="row" style="color:#b42318">${this.t("timeout")}</div>`)
          + (["error", "timeout"].includes(m.step) && this.heldOnReader(m) ? `<div class="muted">${this.t("replace_restored")}</div>` : "");
        if (m.temp != null) {
          // PUSH terminal (F34 Lite...): enrolled on its menu under a temporary UserID.
          const tdigits = String(m.temp).split("").map((c) => `<span class="key big">${c}</span>`).join("");
          const who = esc(p?.name || "") + (this.plain() ? "" : ` (${esc(cat?.name || "")})`);
          inner = `${head}${this.menuAccess(m)}<b style="font-weight:500">${this.t("push_on_terminal")}</b>
            <div class="row muted"><span class="key">${this.t("push_menu")}</span> → ${this.t("push_users")} → ${this.t("push_new")} → ${this.t("push_user_id")} ${tdigits} → ${this.t("push_finger")} (${this.t("push_any_finger")}) → ${this.t("place_finger")}</div>
            <div class="muted">→ ${this.t("push_back")}</div>
            <div class="muted">${this.t("push_note", { f: esc(this.fingerName(m.physical)), who, t: m.temp })}</div>
            ${cat && !cat.relay ? `<div class="muted">${this.t("no_relay_note", { c: esc(cat.name) })}</div>` : ""}
            ${status}<div class="actions"><button class="btn ${["done", "spread"].includes(m.step) ? "primary" : ""}" data-act="enroll-cancel">${["done", "spread"].includes(m.step) ? this.t("done") : this.t("cancel")}</button></div>`;
        } else
        inner = `${head}<b style="font-weight:500">${this.t("on_keypad")}</b>
          <div class="row muted"><span class="key">*</span><span class="key">#</span>${this.t("admin_code")} → <span class="key">3</span>${this.t("add")} → ${digits}<span class="key">#</span> → ${this.t("place_finger")}</div>
          ${this.plain() ? "" : `<div class="muted"><span class="mono" style="font-size:20px;font-weight:700;color:var(--zk-accent)">${m.user_id}</span> ${this.t("eq_person_cat", { p: m.person, d: m.digit, c: esc(cat?.name || "") })}</div>`}
          ${cat && !cat.relay ? `<div class="muted">${this.t("no_relay_note", { c: esc(cat.name) })}</div>` : ""}
          <div class="muted">${this.t("keypad_note")}</div>
          ${status}<div class="actions"><button class="btn ${["done", "spread"].includes(m.step) ? "primary" : ""}" data-act="enroll-cancel">${["done", "spread"].includes(m.step) ? this.t("done") : this.t("cancel")}</button></div>`;
      }
    } else if (m.kind === "identify") {
      inner = this.renderIdentify(m);
    } else if (m.kind === "card") {
      const persons = this.persons();
      // Opened from a person: the card is for that person; from the activity log: to be chosen.
      const who = m.fixed && this.findPerson(m.person);
      inner = `<div class="row"><h2>${this.t("learn_card")}</h2>${who ? `<b class="muted" style="margin-left:auto">${esc(who.name || this.t("person_no", { n: who.num }))}</b>` : ""}</div>
        ${m.card ? `<div class="detail" style="margin:0"><div><b style="font-weight:500">${this.t("card_detected")}</b><div class="mono" style="font-size:18px">#${m.card}</div>
          <div class="muted">${this.t("unknown_to_device")}</div></div></div>` : `<div class="row muted"><span class="spin"></span>${this.t("card_wait")}</div>`}
        <label class="field">${this.t("enter_card")}<input id="card-no" type="number" min="1" value="${esc(m.cardInput || "")}"></label>
        <div class="row">${who ? `<input type="hidden" id="card-person" value="${who.num}">` : `<label class="field" style="flex:1 1 200px">${this.t("person")}<select id="card-person">${persons.map((p) =>
          `<option value="${p.num}" ${p.num === m.person ? "selected" : ""}>${esc(p.name || p.num)} (${p.num})</option>`).join("")}</select></label>`}
          ${this.plain() ? `<input type="hidden" id="card-digit" value="0">` : `<label class="field" style="flex:1 1 140px">${this.t("category")}<select id="card-digit">${Object.keys(cats).map((d) =>
            `<option value="${d}" ${Number(d) === m.digit ? "selected" : ""}>${esc(cats[d].name)}</option>`).join("")}</select></label>`}
          ${this.maxCards() > 1 ? `<label class="field" style="flex:1 1 140px">${this.t("card_slot")}<select id="card-slot">
            <option value="auto" ${m.slot === "auto" ? "selected" : ""}>${this.t("first_free")}</option>
            ${Array.from({ length: this.maxCards() }, (_, i) => `<option value="${i}" ${String(m.slot) === String(i) ? "selected" : ""}>${this.t("card_n", { n: i + 1 })}</option>`).join("")}</select></label>`
            : `<input type="hidden" id="card-slot" value="0">`}</div>
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="card-save">${this.t("save")}</button></div>`;
    } else if (m.kind === "code") {
      inner = `<h2>${this.t("code_title", { c: esc(this.catName(m.digit)) })}</h2>
        <label class="field">${this.t("code_label")}<input id="code-val" type="password" inputmode="numeric" pattern="[0-9]{1,6}" maxlength="6" autocomplete="off"></label>
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="code-save">${this.t("save")}</button></div>`;
    } else if (m.kind === "assign") {
      const q = (this._s.ref?.quarantine || []).find((x) => x.id === m.item) || {};
      const what = this.t("kind_" + (q.kind || "finger")) + (q.kind === "card" ? ` #${q.card}` : "");
      inner = `<h2>${esc(this.t("assign_item", { k: what }))}</h2>
        <label class="field">${this.t("person")}<select id="as-person">${this.persons().map((p) =>
          `<option value="${p.num}">${esc(p.name || p.num)} (${p.num})</option>`).join("")}</select></label>
        ${this.plain() ? "" : `<label class="field">${this.t("category")}<select id="as-digit">${Object.keys(cats).map((d) => `<option value="${d}">${esc(cats[d].name)}</option>`).join("")}</select></label>`}
        ${q.kind === "finger" ? `<label class="field">${this.t("which_finger")}<select id="as-finger"><option value="">—</option>${FINGER_KEYS.map((_, i) =>
          `<option value="${i}">${esc(this.fingerName(i))}</option>`).join("")}</select></label>` : ""}
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="assign-save">${this.t("save")}</button></div>`;
    } else if (m.kind === "pair") {
      const hasTags = Object.keys(this._s.state?.tags || {}).length > 0;
      inner = `<h2>${this.t("pair_title")}</h2>`;
      if (!hasTags) inner += `<p>${this.t("pair_no_tag")}</p><div class="actions"><button class="btn" data-act="close-modal">${this.t("close")}</button></div>`;
      else if (m.step === "choose") inner += `${this.plain() ? `<input type="hidden" id="pair-digit" value="0">` : `<label class="field">${this.t("category")}<select id="pair-digit">${Object.keys(cats).map((d) =>
          `<option value="${d}">${esc(cats[d].name)}</option>`).join("")}</select></label>`}
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="pair-start">${this.t("start")}</button></div>`;
      else inner += `${m.step === "wait" ? `<div class="row"><span class="spin"></span>${this.t("pair_wait")}</div>`
          : m.step === "done" ? `<div class="row" style="color:#067647;font-weight:500">✓ ${this.t("paired", { n: esc(m.name || "") })}</div>`
          : `<div class="row" style="color:#b42318">${this.t("pair_timeout")}</div>`}
        <div class="actions"><button class="btn ${m.step === "done" ? "primary" : ""}" data-act="pair-cancel">${m.step === "done" ? this.t("done") : this.t("cancel")}</button></div>`;
    } else if (m.kind === "restore") {
      inner = `<h2>${this.t("restore_title", { name: esc(m.name) })}</h2>
        <label class="chk"><input type="radio" name="mode" value="merge" checked>${this.t("merge")}</label>
        <label class="chk"><input type="radio" name="mode" value="replace">${this.t("replace_all")}</label>
        <p class="muted">${this.t("restore_help")}</p>
        <div class="actions"><button class="btn" data-act="close-modal">${this.t("cancel")}</button><button class="btn primary" data-act="restore-ok">${this.t("restore")}</button></div>`;
    }
    return `<div class="modal"><div class="dlg" role="dialog" aria-modal="true">${inner}</div></div>`;
  }
}

if (!customElements.get("zkaccess-native-panel")) customElements.define("zkaccess-native-panel", ZkAccessPanel);
