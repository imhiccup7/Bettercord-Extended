    // === CUSTOM OVERLAY: RNNoise, Keep calls alive & low power, Enhanced Bluetooth/Mic, Online duration ===
    // RNNoise UI replacement for Discord's Noise Suppression picker (VoiceProcessingOptions & NoiseSuppressionKrispSetting).
    // Replaces the non-working Krisp option and Krisp branding with live RNNoise / Standard / None controls.
    function rnnoiseModeValue() {
        if (enabled("rnnoise")) return "RNNOISE";
        try {
            const media = inspectedExport(/*__MOD_MEDIA_ENGINE__*/2137, "default");
            if (media && typeof media.getNoiseSuppression === "function" && media.getNoiseSuppression()) return "STANDARD";
        } catch (_) {}
        return "NONE";
    }
    function rnnoiseSetMode(mode) {
        const audio = inspectedExport(/*__MOD_AUDIO_ACTIONS__*/5602, "default");
        if (mode === "RNNOISE") {
            setSetting("rnnoise", true);
            try { if (audio && typeof audio.setNoiseCancellation === "function") audio.setNoiseCancellation(false); } catch (_) {}
            try { if (audio && typeof audio.setNoiseSuppression === "function") audio.setNoiseSuppression(false); } catch (_) {}
        } else if (mode === "STANDARD") {
            setSetting("rnnoise", false);
            try { if (audio && typeof audio.setNoiseCancellation === "function") audio.setNoiseCancellation(false); } catch (_) {}
            try { if (audio && typeof audio.setNoiseSuppression === "function") audio.setNoiseSuppression(true); } catch (_) {}
        } else {
            setSetting("rnnoise", false);
            try { if (audio && typeof audio.setNoiseCancellation === "function") audio.setNoiseCancellation(false); } catch (_) {}
            try { if (audio && typeof audio.setNoiseSuppression === "function") audio.setNoiseSuppression(false); } catch (_) {}
        }
    }
    function rnnoiseSubLabel() {
        return settings.rnnoiseVad > 0
            ? tr("Offline neural \u00b7 {mix}% \u00b7 Gate {vad}%", {mix:settings.rnnoiseMix, vad:settings.rnnoiseVad})
            : tr("Offline neural \u00b7 {mix}%", {mix:settings.rnnoiseMix});
    }
    function BettercordNoiseSuppressionSection() {
        useSettings("rnnoise");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const media = inspectedExport(/*__MOD_MEDIA_ENGINE__*/2137, "default");
            if (!media || typeof media.addChangeListener !== "function") return undefined;
            const onChange = () => bump(n => n + 1);
            try { media.addChangeListener(onChange); } catch (_) { return undefined; }
            return () => { try { if (typeof media.removeChangeListener === "function") media.removeChangeListener(onChange); } catch (_) {} };
        }, []);
        const ui = reviewUI();
        if (!React || !RN) return null;
        const RadioGroup = inspectedExport(/*__MOD_TABLE_RADIO_GROUP__*/6946, "TableRadioGroup");
        const RadioRow = inspectedExport(/*__MOD_TABLE_RADIO_ROW__*/6949, "TableRadioRow");
        const Text = inspectedExport(/*__MOD_TEXT__*/5762, "Text");
        const value = rnnoiseModeValue();
        const rows = [
            ["RNNOISE", tr("RNNoise"), rnnoiseSubLabel()],
            ["STANDARD", tr("Standard"), tr("Discord's built-in noise suppression")],
            ["NONE", tr("None"), null]
        ];
        const footer = el(RN.View, {style:{paddingHorizontal:16, paddingTop:6, paddingBottom:8}},
            Text ? el(Text, {variant:"text-xs/normal", color:"text-muted"}, tr("Powered by RNNoise (open-source, runs offline on your phone)."))
                : el(RN.Text, {style:{color:"#949ba4", fontSize:12}}, tr("Powered by RNNoise (open-source, runs offline on your phone).")));
        if (RadioGroup && RadioRow) {
            return el(RN.View, null,
                el(RadioGroup, {title:tr("Noise Suppression"), hasIcons:false, value, onChange:next => { if (next !== value) haptic("SELECTION"); rnnoiseSetMode(next); }},
                    rows.map(([id, label, subLabel]) => el(RadioRow, {key:id, value:id, label, subLabel}))),
                footer);
        }
        const Group = ui.TableRowGroup || RN.View;
        return el(RN.View, null,
            el(Group, {title:tr("Noise Suppression")},
                rows.map(([id, label, subLabel]) => ui.TableRow && el(ui.TableRow, {key:id, label:(value === id ? "\u2713 " : "") + label, subLabel, onPress:() => rnnoiseSetMode(id)}))),
            footer);
    }
    function rnnoiseKrispSettingHook(exports) {
        const def = exports && exports.default;
        if (!def || typeof def !== "object") return exports;
        return replaceValue(exports, "default", Object.assign({}, def, {
            useOptions() {
                useSettings("rnnoise");
                return [
                    {value:"RNNOISE", label:tr("RNNoise"), disabled:false},
                    {value:"STANDARD", label:tr("Standard"), disabled:false},
                    {value:"NONE", label:tr("None"), disabled:false}
                ];
            },
            useValue() {
                useSettings("rnnoise");
                return rnnoiseModeValue();
            },
            onValueChange(next) { rnnoiseSetMode(next); }
        }));
    }

    // Keep calls alive & low power (callSleep): native CallPower (extensions/power) holds a renewed
    // PARTIAL_WAKE_LOCK and optional WifiLock during foreground calls, reports screen-off state and
    // recent process exit reason through FileModule.saveFileToGallery, suppresses 3-minute alone
    // disconnects, and pauses incoming video decoding while the phone sleeps.
    const POWER_PREFIX = "bettercord-power-v1:";
    const callSleep = {initialized:false, appState:"active", sleeping:false, recheckTimer:null, pausedUsers:new Set(), seenEvents:new Set(), lastErr:"",
        status:{screenOff:false, ignoringBattery:false, callActive:false, serviceActive:false, wakeHeld:false, wifiHeld:false, events:[], lastExit:null}, listeners:new Set()};
    function callSleepLogErr(op, err) {
        const msg = op + " failed: " + dlogText(err);
        if (msg !== callSleep.lastErr) { callSleep.lastErr = msg; dlog("W", "callSleep", msg); }
    }
    function powerCall(action, arg) {
        if (!files || typeof files.saveFileToGallery !== "function") return Promise.reject(new Error("unavailable"));
        return Promise.resolve().then(() => files.saveFileToGallery(POWER_PREFIX + action, arg || "", ""));
    }
    function callSleepEmit() { callSleep.listeners.forEach(fn => { try { fn(); } catch (_) {} }); }
    function applyCallPowerStatus(raw) {
        try {
            const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
            if (parsed && typeof parsed === "object") {
                const events = Array.isArray(parsed.events) ? parsed.events.filter(x => typeof x === "string") : [];
                for (let i = 0; i < events.length; i++) {
                    const line = events[i];
                    if (!callSleep.seenEvents.has(line)) {
                        callSleep.seenEvents.add(line);
                        dlog("I", "callSleep", line);
                    }
                }
                if (callSleep.seenEvents.size > 120) callSleep.seenEvents.clear();
                callSleep.status = {
                    screenOff:!!parsed.screenOff,
                    ignoringBattery:!!parsed.ignoringBattery,
                    callActive:!!parsed.callActive,
                    serviceActive:!!parsed.serviceActive,
                    wakeHeld:!!parsed.wakeHeld,
                    wifiHeld:!!parsed.wifiHeld,
                    events,
                    lastExit:parsed.lastExit && typeof parsed.lastExit === "object" ? parsed.lastExit : null
                };
                callSleepEmit();
            }
        } catch (_) {}
        return callSleep.status;
    }
    function callSleepRefreshStatus() {
        return powerCall("status", "").then(applyCallPowerStatus).catch(err => { callSleepLogErr("status", err); return callSleep.status; });
    }
    function callSleepInCall() {
        try {
            const vs = inspectedExport(/*__MOD_VOICE_STATE__*/5445, "default");
            if (vs && typeof vs.getCurrentClientVoiceChannelId === "function") return vs.getCurrentClientVoiceChannelId() != null;
        } catch (_) {}
        return false;
    }
    function callSleepClearRecheck() {
        if (callSleep.recheckTimer) {
            try { if (typeof global.clearTimeout === "function") global.clearTimeout(callSleep.recheckTimer); } catch (_) {}
            callSleep.recheckTimer = null;
        }
    }
    function callSleepPauseUser(uid, me, audio, media) {
        if (!uid || uid === me || callSleep.pausedUsers.has(uid)) return;
        const already = media && typeof media.isLocalVideoDisabled === "function" ? media.isLocalVideoDisabled(uid) : false;
        if (!already) {
            callSleep.pausedUsers.add(uid);
            audio.setDisableLocalVideo(uid, "DISABLED", "default", false, false);
        }
    }
    function callSleepPauseVideos() {
        if (!settings.callSleepPauseVideo && !settings.callSleepPauseCamera) return;
        try {
            const audio = inspectedExport(/*__MOD_AUDIO_ACTIONS__*/5602, "default");
            const media = inspectedExport(/*__MOD_MEDIA_ENGINE__*/2137, "default");
            if (!audio) return;
            if (settings.callSleepPauseVideo && typeof audio.setDisableLocalVideo === "function") {
                const vs = inspectedExport(/*__MOD_VOICE_STATE__*/5445, "default");
                const channelId = vs && typeof vs.getCurrentClientVoiceChannelId === "function" ? vs.getCurrentClientVoiceChannelId() : null;
                const states = channelId != null && vs && typeof vs.getVoiceStatesForChannel === "function" ? vs.getVoiceStatesForChannel(channelId) : null;
                const me = userStore && typeof userStore.getCurrentUser === "function" ? (userStore.getCurrentUser() || {}).id : null;
                if (states && typeof states === "object") {
                    for (const uid of Object.keys(states)) callSleepPauseUser(uid, me, audio, media);
                }
            }
            if (settings.callSleepPauseCamera && typeof audio.setVideoEnabled === "function") {
                const camOn = media && typeof media.isVideoEnabled === "function" ? media.isVideoEnabled() : false;
                if (camOn) audio.setVideoEnabled(false);
            }
        } catch (_) {}
    }
    function callSleepResumeVideos() {
        if (!callSleep.pausedUsers.size) return;
        try {
            const audio = inspectedExport(/*__MOD_AUDIO_ACTIONS__*/5602, "default");
            if (audio && typeof audio.setDisableLocalVideo === "function") {
                callSleep.pausedUsers.forEach(uid => {
                    try { audio.setDisableLocalVideo(uid, "MANUAL_ENABLED", "default", false, false); } catch (_) {}
                });
            }
        } catch (_) {}
        callSleep.pausedUsers.clear();
    }
    function callSleepSetSleeping(next) {
        if (next === callSleep.sleeping) return;
        callSleep.sleeping = next;
        if (next) {
            dlog("I", "callSleep", "entering low power mode");
            callSleepPauseVideos();
        } else {
            dlog("I", "callSleep", "exiting low power mode");
            callSleepResumeVideos();
        }
        callSleepEmit();
    }
    function callSleepSync(reason) {
        if (!enabled("callSleep") || !callSleepInCall()) {
            callSleepClearRecheck();
            callSleepSetSleeping(false);
            if (reason === "setting") callSleepRefreshStatus();
            return;
        }
        if (callSleep.appState === "active") {
            callSleepClearRecheck();
            callSleepSetSleeping(false);
            callSleepRefreshStatus();
            return;
        }
        if (settings.callSleepMode === "background") {
            callSleepClearRecheck();
            callSleepSetSleeping(true);
            return;
        }
        callSleepRefreshStatus().then(st => {
            if (!enabled("callSleep") || !callSleepInCall() || callSleep.appState === "active") {
                callSleepClearRecheck();
                callSleepSetSleeping(false);
                return;
            }
            if (st && st.screenOff) {
                callSleepClearRecheck();
                callSleepSetSleeping(true);
            } else if (!callSleep.recheckTimer && typeof global.setTimeout === "function") {
                callSleep.recheckTimer = global.setTimeout(() => {
                    callSleep.recheckTimer = null;
                    if (enabled("callSleep") && callSleepInCall() && callSleep.appState !== "active") {
                        callSleepRefreshStatus().then(st2 => {
                            if (st2 && st2.screenOff && enabled("callSleep") && callSleepInCall() && callSleep.appState !== "active")
                                callSleepSetSleeping(true);
                        });
                    }
                }, 3000);
            }
        });
    }
    function callSleepInit(disp) {
        if (callSleep.initialized || !disp || typeof disp.subscribe !== "function") return;
        callSleep.initialized = true;
        try { disp.subscribe("VOICE_CHANNEL_SELECT", () => later(() => callSleepSync("voice"), 0)); } catch (_) {}
        try { disp.subscribe("RTC_CONNECTION_STATE", ev => {
            if (ev && ev.state === "DISCONNECTED") { callSleepClearRecheck(); callSleepSetSleeping(false); }
            else later(() => callSleepSync("rtc"), 0);
        }); } catch (_) {}
        try { disp.subscribe("RTC_CONNECTION_VIDEO", ev => {
            if (!ev || !callSleep.sleeping || !enabled("callSleep") || !settings.callSleepPauseVideo || !ev.userId || ev.streamId == null) return;
            try {
                const audio = inspectedExport(/*__MOD_AUDIO_ACTIONS__*/5602, "default");
                const media = inspectedExport(/*__MOD_MEDIA_ENGINE__*/2137, "default");
                const me = userStore && typeof userStore.getCurrentUser === "function" ? (userStore.getCurrentUser() || {}).id : null;
                if (audio && typeof audio.setDisableLocalVideo === "function") callSleepPauseUser(String(ev.userId), me, audio, media);
            } catch (_) {}
        }); } catch (_) {}
        try { disp.subscribe("LOGOUT", () => { callSleepClearRecheck(); callSleepSetSleeping(false); }); } catch (_) {}
        try {
            if (RN && RN.AppState && typeof RN.AppState.addEventListener === "function") {
                callSleep.appState = RN.AppState.currentState || "active";
                RN.AppState.addEventListener("change", next => {
                    callSleep.appState = next || "active";
                    callSleepSync("appstate");
                });
            }
        } catch (_) {}
    }
    function callSleepIdleHook(exports) {
        try {
            const mgr = exports && exports.default;
            const timeout = mgr && mgr.idleTimeout;
            if (timeout && typeof timeout.start === "function" && !timeout.start.__bcCallSleep) {
                const origStart = timeout.start;
                const wrapped = function () {
                    if (enabled("callSleep") && settings.callSleepNoIdle) return;
                    return origStart.apply(this, arguments);
                };
                wrapped.__bcCallSleep = true;
                timeout.start = wrapped;
            }
        } catch (_) {}
        return exports;
    }

    // Core call-notification cleanup guard: prevents Discord 359.24's CallStyle ongoing notification (8761)
    // and screenshare boot handler from staying stuck ticking after leaving a call or switching it to PC.
    const CALL_NOTIF_HANDLER_ID = 9000;
    const callNotifState = {
        initialized:false,
        sawCall:false,
        voiceHandlerActive:false,
        otherHandlers:new Set(),
        timer1:null,
        timer2:null,
        appWatch:false
    };
    function callNotifInCall() {
        try {
            const rtc = inspectedExport(/*__MOD_RTC_CONNECTION_STORE__*/5449, "default");
            if (rtc) {
                if (typeof rtc.getChannelId === "function" && rtc.getChannelId() != null) return true;
                if (typeof rtc.isDisconnected === "function" && !rtc.isDisconnected()) return true;
            }
        } catch (_) {}
        try {
            const vs = inspectedExport(/*__MOD_VOICE_STATE__*/5445, "default");
            if (vs && typeof vs.getCurrentClientVoiceChannelId === "function" && vs.getCurrentClientVoiceChannelId() != null) return true;
        } catch (_) {}
        return false;
    }
    function callNotifCancelCleanup() {
        if (callNotifState.timer1 != null) {
            try { if (typeof global.clearTimeout === "function") global.clearTimeout(callNotifState.timer1); } catch (_) {}
            callNotifState.timer1 = null;
        }
        if (callNotifState.timer2 != null) {
            try { if (typeof global.clearTimeout === "function") global.clearTimeout(callNotifState.timer2); } catch (_) {}
            callNotifState.timer2 = null;
        }
    }
    function callNotifClearStaleJs(reason) {
        if (callNotifInCall()) return false;
        const fg = bgKeepAlive.fg || inspectedExport(/*__MOD_FOREGROUND_SERVICE_MANAGER__*/11077, "default");
        if (!fg) return true;
        if (callNotifState.voiceHandlerActive && typeof fg.removeServiceHandler === "function") {
            callNotifState.voiceHandlerActive = false;
            dlog("I", "callNotif", "clearing stale voice handler " + CALL_NOTIF_HANDLER_ID + " (" + reason + ")");
            try { fg.removeServiceHandler(CALL_NOTIF_HANDLER_ID); } catch (_) {}
        }
        if (!screenshareState.busy && typeof screenshareClearBoot === "function") {
            try { screenshareClearBoot(fg); } catch (_) {}
        }
        return true;
    }
    function callNotifRunNativeFallback(reason) {
        if (callNotifInCall()) return;
        callNotifClearStaleJs(reason);
        if (!callNotifState.sawCall) return;
        if (callNotifState.otherHandlers.size > 0 || bgKeepAlive.active || screenshareState.busy) {
            callNotifState.sawCall = false;
            return;
        }
        const fg = bgKeepAlive.fg || inspectedExport(/*__MOD_FOREGROUND_SERVICE_MANAGER__*/11077, "default");
        const finish = () => {
            if (callNotifInCall()) return;
            if (callNotifState.otherHandlers.size > 0 || bgKeepAlive.active || screenshareState.busy) return;
            callNotifState.sawCall = false;
            if (features.callSleep) {
                dlog("I", "callNotif", "running native call-notification clear (" + reason + ")");
                powerCall("clear-call-notif", "").catch(() => {});
            }
        };
        if (fg && typeof fg.isForegroundServiceRunning === "function") {
            try {
                fg.isForegroundServiceRunning(running => {
                    if (running) finish();
                    else if (features.callSleep && !callNotifInCall() && callNotifState.otherHandlers.size === 0 && !bgKeepAlive.active && !screenshareState.busy) {
                        // Also cancel an orphaned 8761 CallStyle shade notification even if ForegroundService already stopped.
                        callNotifState.sawCall = false;
                        dlog("I", "callNotif", "clearing orphaned call notification (" + reason + ")");
                        powerCall("clear-call-notif", "").catch(() => {});
                    } else {
                        callNotifState.sawCall = false;
                    }
                });
                return;
            } catch (_) {}
        }
        finish();
    }
    function callNotifScheduleCleanup(reason) {
        if (typeof global.setTimeout !== "function") return;
        if (!callNotifState.sawCall && !callNotifState.voiceHandlerActive && reason === "app_active") return;
        callNotifCancelCleanup();
        callNotifState.timer1 = global.setTimeout(() => {
            callNotifState.timer1 = null;
            callNotifClearStaleJs(reason);
        }, 400);
        callNotifState.timer2 = global.setTimeout(() => {
            callNotifState.timer2 = null;
            callNotifRunNativeFallback(reason);
        }, 3500);
    }
    function callNotifHookFgs(exports) {
        const origDef = exports && exports.default;
        let def = origDef;
        if (!def || def.__bcNotifHooked) return exports;
        if (typeof def.updateServiceHandler === "function") {
            def = hookExport(def, "updateServiceHandler", (orig, self, args) => {
                const hid = args[0], notif = args[1];
                if (notif == null) {
                    if (hid === CALL_NOTIF_HANDLER_ID) callNotifState.voiceHandlerActive = false;
                    else callNotifState.otherHandlers.delete(hid);
                } else if (hid === CALL_NOTIF_HANDLER_ID) {
                    callNotifState.voiceHandlerActive = true;
                    callNotifState.sawCall = true;
                } else if (hid !== SCREENSHARE_BOOT_KEY) {
                    callNotifState.otherHandlers.add(hid);
                }
                return orig.apply(self, args);
            });
        }
        if (typeof def.removeServiceHandler === "function") {
            def = hookExport(def, "removeServiceHandler", (orig, self, args) => {
                const hid = args[0];
                if (hid === CALL_NOTIF_HANDLER_ID) callNotifState.voiceHandlerActive = false;
                else callNotifState.otherHandlers.delete(hid);
                return orig.apply(self, args);
            });
        }
        if (typeof def.addServiceHandler === "function") {
            def = hookExport(def, "addServiceHandler", (orig, self, args) => {
                const res = orig.apply(self, args);
                if (res && typeof res.then === "function") {
                    res.then(hid => { if (hid != null && hid !== CALL_NOTIF_HANDLER_ID && hid !== SCREENSHARE_BOOT_KEY) callNotifState.otherHandlers.add(hid); }, () => {});
                }
                return res;
            });
        }
        try { def.__bcNotifHooked = true; } catch (_) {}
        return def === origDef ? exports : replaceValue(exports, "default", def);
    }
    function callNotifInit(disp) {
        if (callNotifState.initialized || !disp || typeof disp.subscribe !== "function") return;
        callNotifState.initialized = true;
        try { disp.subscribe("RTC_CONNECTION_STATE", ev => {
            if (!ev || ev.state === "DISCONNECTED") callNotifScheduleCleanup("rtc");
            else { callNotifState.sawCall = true; callNotifCancelCleanup(); }
        }); } catch (_) {}
        try { disp.subscribe("VOICE_CHANNEL_SELECT", ev => {
            if (!ev || !ev.channelId) callNotifScheduleCleanup("select");
            else { callNotifState.sawCall = true; callNotifCancelCleanup(); }
        }); } catch (_) {}
        try { disp.subscribe("VOICE_STATE_UPDATES", ev => {
            try {
                const list = ev && Array.isArray(ev.voiceStates) ? ev.voiceStates : null;
                if (!list || !list.length) return;
                const me = currentId();
                if (!me) return;
                const mine = list.find(v => v && String(v.userId) === String(me));
                if (!mine) return;
                const auth = inspectedExport(/*__MOD_AUTH_STORE__*/502, "default");
                const mySession = auth && typeof auth.getSessionId === "function" ? auth.getSessionId() : null;
                if (!mine.channelId || (mySession && mine.sessionId && mine.sessionId !== mySession)) {
                    callNotifScheduleCleanup(mine.channelId ? "switched_device" : "voice_left");
                }
            } catch (_) {}
        }); } catch (_) {}
        try { disp.subscribe("CALL_DELETE", () => callNotifScheduleCleanup("call_delete")); } catch (_) {}
        try { disp.subscribe("CONNECTION_OPEN", () => callNotifScheduleCleanup("conn_open")); } catch (_) {}
        try { disp.subscribe("LOGOUT", () => callNotifScheduleCleanup("logout")); } catch (_) {}
        try {
            if (!callNotifState.appWatch && RN && RN.AppState && typeof RN.AppState.addEventListener === "function") {
                callNotifState.appWatch = true;
                RN.AppState.addEventListener("change", next => {
                    if (next === "active" && !callNotifInCall()) callNotifScheduleCleanup("app_active");
                });
            }
        } catch (_) {}
    }

    // Keep Bluetooth audio clear & microphone input selector (noHandsfree / micInput): native Handsfree (extensions/audio)
    // fixes reported Bluetooth output status and switches AudioRecord's preferred input via FileModule.readFile.
    const AUDIO_PREFIX = "bettercord-audio-v1:";
    const audioState = {listeners:new Set(), status:{micInput:"auto", callActive:false, noHandsfree:false, btConnected:false,
        btName:"", phoneMicName:"", wiredMicName:"", btMicName:"", activeMicKind:"none", activeMicName:""}};
    function audioEmit() { audioState.listeners.forEach(fn => { try { fn(); } catch (_) {} }); }
    function audioCall(action, arg) {
        if (!files || typeof files.readFile !== "function") return Promise.reject(new Error("unavailable"));
        return Promise.resolve().then(() => files.readFile(AUDIO_PREFIX + action, arg || ""));
    }
    function applyAudioStatus(raw) {
        try {
            const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
            if (parsed && typeof parsed === "object") {
                audioState.status = {
                    micInput:typeof parsed.micInput === "string" ? parsed.micInput : settings.micInput,
                    callActive:!!parsed.callActive,
                    noHandsfree:!!parsed.noHandsfree,
                    btConnected:!!parsed.btConnected,
                    btName:typeof parsed.btName === "string" ? parsed.btName : "",
                    phoneMicName:typeof parsed.phoneMicName === "string" ? parsed.phoneMicName : "",
                    wiredMicName:typeof parsed.wiredMicName === "string" ? parsed.wiredMicName : "",
                    btMicName:typeof parsed.btMicName === "string" ? parsed.btMicName : "",
                    activeMicKind:typeof parsed.activeMicKind === "string" ? parsed.activeMicKind : "none",
                    activeMicName:typeof parsed.activeMicName === "string" ? parsed.activeMicName : ""
                };
                audioEmit();
            }
        } catch (_) {}
    }
    function audioRefreshStatus() {
        return audioCall("status", "").then(applyAudioStatus).catch(() => {});
    }
    function audioSetMic(mode) {
        return audioCall("set-mic", mode).then(applyAudioStatus).catch(() => {});
    }
    function micShortLabel(mode) {
        if (mode === "phone") return tr("Phone mic");
        if (mode === "wired") return tr("Wired / USB mic");
        if (mode === "bluetooth") return tr("Bluetooth mic");
        return tr("Auto");
    }
    function micOptionHint(mode, st) {
        if (mode === "phone") return st.phoneMicName ? st.phoneMicName + " \u00b7 " + tr("Keeps Bluetooth output clear") : tr("Built-in mic \u00b7 Keeps Bluetooth output clear");
        if (mode === "wired") return st.wiredMicName ? st.wiredMicName + " \u00b7 " + tr("Keeps Bluetooth output clear") : tr("Uses Auto until a wired or USB mic connects.");
        if (mode === "bluetooth") return st.btMicName ? st.btMicName + " \u00b7 " + tr("Uses hands-free quality on classic Bluetooth") : tr("Uses hands-free quality on classic Bluetooth");
        return tr("Let Android pick automatically.");
    }
    function BettercordAudioInputSheet(props) {
        useSettings("micInput");
        useSettings("noHandsfree");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            audioState.listeners.add(onUpdate);
            audioRefreshStatus();
            return () => { audioState.listeners.delete(onUpdate); };
        }, []);
        const ui = reviewUI();
        const RadioGroup = inspectedExport(/*__MOD_TABLE_RADIO_GROUP__*/6946, "TableRadioGroup");
        const RadioRow = inspectedExport(/*__MOD_TABLE_RADIO_ROW__*/6949, "TableRadioRow");
        const Text = inspectedExport(/*__MOD_TEXT__*/5762, "Text");
        const st = audioState.status;
        const value = settings.micInput || "auto";
        const rows = [
            ["auto", tr("Auto"), micOptionHint("auto", st)],
            ["phone", tr("Phone microphone"), micOptionHint("phone", st)],
            ["wired", tr("Wired / USB microphone"), micOptionHint("wired", st)],
            ["bluetooth", tr("Bluetooth headset mic"), micOptionHint("bluetooth", st)]
        ];
        const select = next => {
            if (next !== value) haptic("SELECTION");
            setSetting("micInput", next);
            if (ui.sheets && typeof ui.sheets.hideActionSheet === "function" && props && props.sheetKey) {
                try { ui.sheets.hideActionSheet(props.sheetKey); } catch (_) {}
            }
        };
        const body = RadioGroup && RadioRow
            ? el(RadioGroup, {title:tr("Microphone input"), hasIcons:false, value, onChange:select},
                rows.map(([id, label, subLabel]) => el(RadioRow, {key:id, value:id, label, subLabel})))
            : el(ui.TableRowGroup || RN.View, {title:tr("Microphone input")},
                rows.map(([id, label, subLabel]) => ui.TableRow ? el(ui.TableRow, {key:id, label:(value === id ? "\u2713 " : "") + label, subLabel, onPress:() => select(id)}) : null));
        const note = el(RN.View, {style:{paddingHorizontal:16, paddingTop:8, paddingBottom:16}},
            Text ? el(Text, {variant:"text-xs/normal", color:"text-muted"}, tr("Phone and wired mics keep Bluetooth headphones in high-quality audio. Classic Bluetooth mics switch to hands-free quality."))
                : el(RN.Text, {style:{color:"#949ba4", fontSize:12}}, tr("Phone and wired mics keep Bluetooth headphones in high-quality audio. Classic Bluetooth mics switch to hands-free quality.")));
        const inner = el(RN.View, {style:{paddingHorizontal:16, paddingBottom:8}}, body, note);
        if (ui.ActionSheet && ui.Header) {
            return el(ui.ActionSheet, {scrollable:false},
                el(ui.Header, {title:tr("Change Audio Input")}),
                inner);
        }
        return inner;
    }
    function showAudioInputSelector() {
        const ui = reviewUI();
        if (!ui.showSheet) return;
        const key = "BettercordAudioInputSheet";
        try { ui.showSheet({key, content:el(BettercordAudioInputSheet, {sheetKey:key}), stackingBehavior:"stack"}); } catch (_) {}
    }
    function BettercordAudioInputButton() {
        useSettings("micInput");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            audioState.listeners.add(onUpdate);
            audioRefreshStatus();
            return () => { audioState.listeners.delete(onUpdate); };
        }, []);
        if (!React || !RN) return null;
        const rowMod = inspectedExport(/*__MOD_TABLE_ROW__*/6857, "TableRow");
        const RowIcon = inspectedExport(/*__MOD_TABLE_ROW_ICON__*/6869, "TableRowIcon");
        const RowArrow = inspectedExport(/*__MOD_TABLE_ROW__*/6857, "Arrow") || inspectedExport(/*__MOD_TABLE_ROW_ARROW__*/6870, "TableRowArrow");
        const MicIcon = bcIcon(/*__MOD_ICON_MIC__*/12665, "MicrophoneIcon");
        if (!rowMod) return null;
        const sub = audioState.status.activeMicName && audioState.status.callActive
            ? micShortLabel(settings.micInput) + " \u00b7 " + audioState.status.activeMicName
            : micShortLabel(settings.micInput);
        return el(rowMod, {
            key:"bc-audio-input",
            label:tr("Change Audio Input"),
            subLabel:sub,
            icon:RowIcon && MicIcon ? el(RowIcon, {source:MicIcon}) : null,
            trailing:RowArrow ? el(RowArrow, null) : null,
            onPress:showAudioInputSelector
        });
    }
    function audioInputRow(orig, self, args) {
        const row = orig.apply(self, args);
        if (!features.noHandsfree || !React || !RN || !row) return row;
        return el(React.Fragment, null, row, el(BettercordAudioInputButton, {key:"bc-audio-input"}));
    }

    // Online duration (onlineTime): observes Discord's own PRESENCE_UPDATES / CONNECTION_OPEN events (no polling, no network)
    // and records how long tracked users (friends by default) spend in Online, Idle, Do Not Disturb, and Offline / Invisible.
    const ONLINE_MAX_USERS = 1000, ONLINE_MAX_SEEN = 500;
    const onlineTracker = {initialized:false, users:new Map(), lastSeen:new Map(), listeners:new Set()};
    function onlineTimeEmit() {
        if (!onlineTracker.listeners.size) return;
        onlineTracker.listeners.forEach(fn => { try { fn(); } catch (_) {} });
    }
    function onlineTimeNormStatus(raw) {
        if (raw === "online" || raw === "idle" || raw === "dnd") return raw;
        return "offline";
    }
    function onlineTimeIsTracked(userId) {
        if (typeof userId !== "string" || !userId) return false;
        try {
            const uStore = userStore || inspectedExport(/*__MOD_USER_STORE__*/1389, "default");
            const me = uStore && typeof uStore.getCurrentUser === "function" ? uStore.getCurrentUser() : null;
            if (me && me.id === userId) return false;
        } catch (_) {}
        if (!settings.onlineTimeFriendsOnly) return true;
        try {
            const rel = inspectedExport(/*__MOD_RELATIONSHIP_STORE__*/5186, "default");
            if (rel && typeof rel.isFriend === "function") return !!rel.isFriend(userId);
        } catch (_) {}
        return false;
    }
    function onlineTimePrune() {
        let changed = false;
        onlineTracker.users.forEach((_, uid) => {
            if (!onlineTimeIsTracked(uid)) { onlineTracker.users.delete(uid); changed = true; }
        });
        onlineTracker.lastSeen.forEach((_, uid) => {
            if (!onlineTimeIsTracked(uid)) { onlineTracker.lastSeen.delete(uid); changed = true; }
        });
        if (changed) onlineTimeEmit();
    }
    function onlineTimeRecord(userId, rawStatus, exact) {
        if (!onlineTimeIsTracked(userId)) return false;
        const next = onlineTimeNormStatus(rawStatus);
        const now = Date.now();
        const prev = onlineTracker.users.get(userId);
        if (next === "offline") {
            if (!prev) return false;
            onlineTracker.users.delete(userId);
            onlineTracker.lastSeen.set(userId, {at:now, lastStatus:prev.status, sessionMs:Math.max(0, now - prev.sessionSince), exact:prev.exact});
            if (onlineTracker.lastSeen.size > ONLINE_MAX_SEEN) {
                const oldest = onlineTracker.lastSeen.keys().next().value;
                if (oldest !== undefined) onlineTracker.lastSeen.delete(oldest);
            }
            return true;
        }
        if (!prev) {
            if (!settings.onlineTimeFriendsOnly && onlineTracker.users.size >= ONLINE_MAX_USERS) {
                const oldest = onlineTracker.users.keys().next().value;
                if (oldest !== undefined) onlineTracker.users.delete(oldest);
            }
            onlineTracker.users.set(userId, {sessionSince:now, statusSince:now, status:next, exact:!!exact, statusExact:!!exact, totals:{online:0, idle:0, dnd:0}});
            onlineTracker.lastSeen.delete(userId);
            return true;
        }
        if (prev.status !== next) {
            const elapsed = Math.max(0, now - prev.statusSince);
            if (prev.totals && typeof prev.totals[prev.status] === "number") prev.totals[prev.status] += elapsed;
            prev.status = next;
            prev.statusSince = now;
            prev.statusExact = true;
            return true;
        }
        return false;
    }
    function onlineTimeSeed() {
        let changed = false;
        try {
            const pres = inspectedExport(/*__MOD_PRESENCE_STORE__*/5623, "default");
            const rel = inspectedExport(/*__MOD_RELATIONSHIP_STORE__*/5186, "default");
            if (!pres || typeof pres.getStatus !== "function") return false;
            if (settings.onlineTimeFriendsOnly) {
                const ids = rel && typeof rel.getFriendIDs === "function" ? rel.getFriendIDs() : [];
                if (Array.isArray(ids)) {
                    for (let i = 0; i < ids.length; i++) {
                        const id = ids[i];
                        if (typeof id === "string" && onlineTimeRecord(id, pres.getStatus(id), false)) changed = true;
                    }
                }
            } else {
                const uStore = userStore || inspectedExport(/*__MOD_USER_STORE__*/1389, "default");
                const users = uStore && typeof uStore.getUsers === "function" ? uStore.getUsers() : null;
                if (users && typeof users === "object") {
                    const keys = Object.keys(users);
                    for (let i = 0; i < keys.length && onlineTracker.users.size < ONLINE_MAX_USERS; i++) {
                        if (onlineTimeRecord(keys[i], pres.getStatus(keys[i]), false)) changed = true;
                    }
                }
            }
            if (changed) onlineTimeEmit();
        } catch (_) {}
        return changed;
    }
    function onlineTimeEvent(ev) {
        if (!ev || !enabled("onlineTime")) return;
        const t = ev.type;
        if (t === "LOGOUT") {
            onlineTracker.users.clear();
            onlineTracker.lastSeen.clear();
            onlineTimeEmit();
            return;
        }
        if (t === "CONNECTION_OPEN" || t === "CONNECTION_OPEN_SUPPLEMENTAL" || t === "PRESENCES_REPLACE") {
            let changed = onlineTimeSeed();
            if (Array.isArray(ev.presences)) {
                for (let i = 0; i < ev.presences.length; i++) {
                    const p = ev.presences[i];
                    if (p && p.user && typeof p.user.id === "string" && onlineTimeRecord(p.user.id, p.status, false)) changed = true;
                }
            }
            if (changed) onlineTimeEmit();
            return;
        }
        if (t === "PRESENCE_UPDATES" && Array.isArray(ev.updates)) {
            let changed = false;
            for (let i = 0; i < ev.updates.length; i++) {
                const u = ev.updates[i];
                if (u && u.user && typeof u.user.id === "string" && onlineTimeRecord(u.user.id, u.status, true)) changed = true;
            }
            if (changed) onlineTimeEmit();
            return;
        }
        if (t === "PRESENCE_UPDATE" && ev.user && typeof ev.user.id === "string") {
            if (onlineTimeRecord(ev.user.id, ev.status, true)) onlineTimeEmit();
        }
    }
    function onlineTimeInit(disp) {
        if (onlineTracker.initialized || !disp || typeof disp.subscribe !== "function") return;
        onlineTracker.initialized = true;
        const events = ["CONNECTION_OPEN", "CONNECTION_OPEN_SUPPLEMENTAL", "PRESENCES_REPLACE", "PRESENCE_UPDATES", "PRESENCE_UPDATE", "LOGOUT"];
        for (let i = 0; i < events.length; i++) {
            try { disp.subscribe(events[i], onlineTimeEvent); } catch (_) {}
        }
        if (enabled("onlineTime")) later(onlineTimeSeed, 0);
    }
    function onlineTimeFmt(ms) {
        const mins = Math.max(0, Math.floor(ms / 60000));
        if (mins < 1) return tr("< 1m");
        if (mins < 60) return tr("{n}m", {n:mins});
        const h = Math.floor(mins / 60), m = mins % 60;
        if (h < 24) return m > 0 ? tr("{h}h {m}m", {h, m}) : tr("{n}h", {n:h});
        const d = Math.floor(h / 24), rh = h % 24;
        return tr("{d}d {h}h", {d, h:rh});
    }
    function onlineTimeStatusWord(status) {
        if (status === "idle") return tr("Idle");
        if (status === "dnd") return tr("Do Not Disturb");
        if (status === "offline") return tr("Offline / Invisible");
        return tr("Online");
    }
    function onlineTimeLabel(entry, now) {
        const useStatus = !!settings.onlineTimeShowStatus;
        const since = useStatus ? entry.statusSince : entry.sessionSince;
        const exact = useStatus ? entry.statusExact : entry.exact;
        const dur = onlineTimeFmt(now - since) + (exact ? "" : "+");
        return (useStatus ? onlineTimeStatusWord(entry.status) : tr("Online")) + " \u00b7 " + dur;
    }
    function onlineTimeBreakdown(entry, now) {
        if (!settings.onlineTimeShowStatus || !entry || !entry.totals) return null;
        const totals = {
            online:entry.totals.online + (entry.status === "online" ? Math.max(0, now - entry.statusSince) : 0),
            idle:entry.totals.idle + (entry.status === "idle" ? Math.max(0, now - entry.statusSince) : 0),
            dnd:entry.totals.dnd + (entry.status === "dnd" ? Math.max(0, now - entry.statusSince) : 0)
        };
        const parts = [];
        const modes = ["online", "idle", "dnd"];
        for (let i = 0; i < modes.length; i++) {
            const m = modes[i];
            if (totals[m] >= 60000) parts.push(onlineTimeStatusWord(m) + " " + onlineTimeFmt(totals[m]));
        }
        return parts.length > 1 ? parts.join(" \u00b7 ") : null;
    }
    function onlineTimeStatusGlyph(status, size, bgColor) {
        const s = size || 10;
        const color = STATUS_HEX[status] || STATUS_HEX.offline || "#80848e";
        if (status === "offline" || status === "invisible") {
            return el(RN.View, {style:{width:s, height:s, borderRadius:s / 2, borderWidth:2, borderColor:color, backgroundColor:"transparent"}});
        }
        if (status === "idle") {
            const cut = Math.round(s * 0.65);
            return el(RN.View, {style:{width:s, height:s, borderRadius:s / 2, backgroundColor:color, overflow:"hidden"}},
                el(RN.View, {style:{position:"absolute", width:cut, height:cut, borderRadius:cut / 2, top:-1, left:-1, backgroundColor:bgColor || "#2b2d31"}}));
        }
        if (status === "dnd") {
            return el(RN.View, {style:{width:s, height:s, borderRadius:s / 2, backgroundColor:color, alignItems:"center", justifyContent:"center"}},
                el(RN.View, {style:{width:Math.max(4, Math.round(s * 0.58)), height:Math.max(2, Math.round(s * 0.2)), borderRadius:1, backgroundColor:bgColor || "#2b2d31"}}));
        }
        return el(RN.View, {style:{width:s, height:s, borderRadius:s / 2, backgroundColor:color}});
    }
    function OnlineTimeCard(props) {
        useSettings("onlineTime");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            onlineTracker.listeners.add(onUpdate);
            const id = typeof global.setInterval === "function" ? global.setInterval(onUpdate, 30000) : null;
            return () => {
                onlineTracker.listeners.delete(onUpdate);
                if (id !== null && typeof global.clearInterval === "function") global.clearInterval(id);
            };
        }, []);
        const userId = props && props.userId;
        const s = useThemed("onlineCard", c => ({
            bg:c.CARD_BACKGROUND_DEFAULT || "#2b2d31",
            card:{flexDirection:"row", alignItems:"center", gap:10, backgroundColor:c.CARD_BACKGROUND_DEFAULT || "#2b2d31", borderRadius:14, paddingHorizontal:14, paddingVertical:10, marginHorizontal:16, marginTop:8}
        }));
        if (!React || !RN || !enabled("onlineTime") || !settings.onlineTimeProfile || !onlineTimeIsTracked(userId)) return null;
        const entry = onlineTracker.users.get(userId);
        const lastOff = onlineTracker.lastSeen.get(userId);
        if (!entry && !lastOff) return null;
        const now = Date.now();
        const Text = inspectedExport(/*__MOD_TEXT__*/5762, "Text");
        const glyph = onlineTimeStatusGlyph(entry ? entry.status : "offline", 10, s.bg);
        const label = entry ? onlineTimeLabel(entry, now) : tr("Offline / Invisible \u00b7 {time} ago", {time:onlineTimeFmt(now - lastOff.at)});
        const sub = entry
            ? onlineTimeBreakdown(entry, now)
            : lastOff.sessionMs >= 60000
                ? tr("Was {status} for {time}", {status:onlineTimeStatusWord(lastOff.lastStatus), time:onlineTimeFmt(lastOff.sessionMs) + (lastOff.exact ? "" : "+")})
                : null;
        return el(RN.View, {key:"bc-online-time", style:s.card},
            glyph,
            el(RN.View, {style:{flex:1, gap:1}},
                Text ? el(Text, {variant:"text-sm/semibold", color:"text-default"}, label)
                    : el(RN.Text, {style:{color:"#f2f3f5", fontSize:13, fontWeight:"600"}}, label),
                sub ? (Text ? el(Text, {variant:"text-xs/normal", color:"text-muted"}, sub)
                    : el(RN.Text, {style:{color:"#949ba4", fontSize:11}}, sub)) : null));
    }
    function onlineTimeNote(orig, self, args) {
        const tree = orig.apply(self, args), userId = args[0] && args[0].userId;
        if (!React || !RN || !features.onlineTime || typeof userId !== "string") return tree;
        return el(React.Fragment, null, tree, el(OnlineTimeCard, {key:"bc-online-time:" + userId, userId}));
    }

    function NoHandsfreeSettings() {
        useSettings("noHandsfree");
        useSettings("micInput");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            audioState.listeners.add(onUpdate);
            audioRefreshStatus();
            return () => { audioState.listeners.delete(onUpdate); };
        }, []);
        const ui = reviewUI();
        if (!React || !RN) return null;
        const on = enabled("noHandsfree");
        const st = audioState.status;
        const RadioGroup = inspectedExport(/*__MOD_TABLE_RADIO_GROUP__*/6946, "TableRadioGroup");
        const RadioRow = inspectedExport(/*__MOD_TABLE_RADIO_ROW__*/6949, "TableRadioRow");
        const value = settings.micInput || "auto";
        const btTitle = st.btConnected ? tr("Bluetooth headphones connected") : tr("Keep Bluetooth audio clear");
        const btBody = st.btConnected && st.btName
            ? st.btName + " \u00b7 " + (value === "bluetooth" ? tr("Using hands-free mode for Bluetooth mic") : tr("Playing in high-quality audio mode"))
            : st.activeMicName && st.callActive
            ? tr("Active microphone") + ": " + st.activeMicName
            : tr("Connect Bluetooth headphones to keep calls in music quality.");
        const rows = [
            ["auto", tr("Auto"), micOptionHint("auto", st)],
            ["phone", tr("Phone microphone"), micOptionHint("phone", st)],
            ["wired", tr("Wired / USB microphone"), micOptionHint("wired", st)],
            ["bluetooth", tr("Bluetooth headset mic"), micOptionHint("bluetooth", st)]
        ];
        const micPicker = RadioGroup && RadioRow
            ? el(RadioGroup, {key:"mic", title:tr("Microphone input"), hasIcons:false, value, onChange:next => { if (next !== value) haptic("SELECTION"); setSetting("micInput", next); }},
                rows.map(([id, label, subLabel]) => el(RadioRow, {key:id, value:id, label, subLabel})))
            : el(ui.TableRowGroup || RN.View, {key:"mic", title:tr("Microphone input")},
                rows.map(([id, label, subLabel]) => ui.TableRow ? el(ui.TableRow, {key:id, label:(value === id ? "\u2713 " : "") + label, subLabel, onPress:() => setSetting("micInput", id)}) : null));
        return settingsBody(ui, [
            !on ? offCard("status", bcIcon(/*__MOD_ICON_HEADPHONES__*/13561, "HeadphonesIcon"), "noHandsfree")
                : BettercordStatusCard({key:"status", title:btTitle, body:btBody, IconComponent:bcIcon(/*__MOD_ICON_HEADPHONES__*/13561, "HeadphonesIcon"), accent:st.btConnected}),
            micPicker,
            footnote("btMicNote", "Phone and wired mics keep Bluetooth headphones in high-quality audio. Classic Bluetooth mics switch to hands-free quality.")]);
    }
    function RnnoiseSettings() {
        useSettings("rnnoise");
        useLanguage();
        const ui = reviewUI();
        if (!React || !RN) return null;
        const on = enabled("rnnoise");
        const percent = n => tr("{n}%", {n});
        const mixSteps = [50, 70, 85, 100].map(n => ({value:n, label:percent(n)}));
        const vadSteps = [0, 30, 50, 70, 85].map(n => ({value:n, label:percent(n)}));
        return settingsBody(ui, [
            !on ? offCard("status", bcIcon(/*__MOD_ICON_MIC__*/12665, "MicrophoneIcon"), "rnnoise") : null,
            el(PresetOrCustom, {key:"mix", title:"Noise suppression strength", value:settings.rnnoiseMix, disabled:!on, placeholder:100, min:0, max:100,
                inputLabel:tr("Percentage, 0 to 100"), format:percent, presets:mixSteps, onChange:value => setSetting("rnnoiseMix", value),
                hint:"How strongly background noise is removed. Lower it if your voice sounds too processed."}),
            el(PresetOrCustom, {key:"vad", title:"Voice gate threshold", value:settings.rnnoiseVad, disabled:!on, placeholder:0, min:0, max:100,
                inputLabel:tr("Percentage, 0 to 100"), format:percent, presets:vadSteps, onChange:value => setSetting("rnnoiseVad", value),
                hint:"Softly quiets the mic when no speech is detected. Set to 0% to turn off."}),
            footnote("rnnoiseNote", "Runs locally on your phone's mic in real time. Changes apply right away and work with Keep Bluetooth audio clear in calls.")]);
    }
    function CallSleepSettings() {
        useSettings("callSleep");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            callSleep.listeners.add(onUpdate);
            callSleepRefreshStatus();
            return () => { callSleep.listeners.delete(onUpdate); };
        }, []);
        const ui = reviewUI();
        if (!React || !RN) return null;
        const on = enabled("callSleep"), Group = ui.TableRowGroup || RN.View, Switch = ui.TableSwitchRow;
        const st = callSleep.status;
        const title = callSleep.sleeping ? tr("Ultra low power active")
            : st.wakeHeld || st.wifiHeld ? tr("Call locks active")
            : tr("Ready for your next call");
        const body = st.wakeHeld && st.wifiHeld
            ? tr("Keeping CPU and Wi-Fi awake while you're in a call.")
            : st.wakeHeld
            ? tr("Keeping CPU awake while you're in a call.")
            : st.ignoringBattery
            ? tr("Battery optimization is off. Locks turn on automatically in calls.")
            : tr("Turn off battery optimization below so Android won't stop calls.");
        const batteryLabel = st.ignoringBattery ? tr("Unrestricted") : tr("Restricted \u2014 tap to open settings");
        const exitLabel = st.lastExit
            ? st.lastExit.reason + (st.lastExit.when ? " \u00b7 " + st.lastExit.when : "") + (st.lastExit.description ? " \u2014 " + st.lastExit.description : "")
            : tr("No exit recorded yet");
        const lastEvent = Array.isArray(st.events) && st.events.length ? st.events[st.events.length - 1] : tr("No lock events yet");
        const motoKill = !!(st.lastExit && /smartbackground|foreground kill/i.test(String(st.lastExit.description || "")));
        return settingsBody(ui, [
            !on ? offCard("status", bcIcon(/*__MOD_ICON_PHONE__*/12615, "PhoneIcon"), "callSleep")
                : BettercordStatusCard({key:"status", body, title, IconComponent:bcIcon(/*__MOD_ICON_PHONE__*/12615, "PhoneIcon"), accent:callSleep.sleeping || st.wakeHeld || st.wifiHeld}),
            radioGroup(ui, "mode", "Low power mode activates", "callSleepMode", on, [
                ["sleep", "When phone sleeps (screen off)", "Starts after your screen turns off during a call."],
                ["background", "Whenever Discord is in background", "Also saves power when you switch to another app."]]),
            el(Group, {key:"rules", title:tr("During sleep and calls")},
                switchRow(Switch, "callSleepWifiLock", "Keep Wi-Fi awake during calls", "Holds a Wi-Fi lock so calls don't drop. Turn off to test lower battery use."),
                switchRow(Switch, "callSleepNoIdle", "Prevent 3-minute alone disconnect", "Stops Discord from leaving a call after 3 minutes when you're alone."),
                switchRow(Switch, "callSleepPauseVideo", "Pause video decoding when sleeping", "Stops receiving other people's video while sleeping and restores it when you wake."),
                switchRow(Switch, "callSleepPauseCamera", "Turn off my camera when sleeping", "Turns your camera off automatically when low power mode starts.")),
            el(Group, {key:"android", title:tr("Android battery setting")},
                ui.TableRow ? el(ui.TableRow, {key:"battery", label:tr("Battery optimization"), subLabel:batteryLabel,
                    icon:rowIcon(/*__MOD_ICON_SHIELD__*/10895, "ShieldIcon"), disabled:!on, onPress:() => {
                        powerCall("battery-settings", "").then(() => later(callSleepRefreshStatus, 1000)).catch(err => callSleepLogErr("battery-settings", err));
                    }}) : null),
            el(Group, {key:"diag", title:tr("Diagnostics")},
                ui.TableRow ? el(ui.TableRow, {key:"lastExit", label:tr("Last time Discord closed"), subLabel:exitLabel,
                    icon:rowIcon(/*__MOD_ICON_INFO__*/5975, "CircleInformationIcon"), onPress:callSleepRefreshStatus}) : null,
                motoKill && ui.TableRow ? el(ui.TableRow, {key:"motoWarn", label:tr("Killed by Motorola BatteryCare"),
                    subLabel:tr("Set Discord to Always allow in Battery > Manage background apps, or disable com.motorola.batterycare via ADB."),
                    icon:rowIcon(/*__MOD_ICON_SHIELD__*/10895, "ShieldIcon"), onPress:() => powerCall("battery-settings", "").catch(err => callSleepLogErr("battery-settings", err))}) : null,
                ui.TableRow ? el(ui.TableRow, {key:"events", label:tr("Lock event log"), subLabel:lastEvent,
                    icon:rowIcon(/*__MOD_ICON_CLIPBOARD__*/6652, "ClipboardListIcon"), onPress:callSleepRefreshStatus}) : null),
            footnote("callSleepNote", "Fixes Discord's missing Wi-Fi lock and 1-hour wake lock limit only during calls. Locks release immediately when the call ends.")]);
    }
    function OnlineTimeSettings() {
        useSettings("onlineTime");
        useLanguage();
        const [, bump] = React.useState(0);
        React.useEffect(() => {
            const onUpdate = () => bump(n => n + 1);
            onlineTracker.listeners.add(onUpdate);
            const id = typeof global.setInterval === "function" ? global.setInterval(onUpdate, 30000) : null;
            return () => {
                onlineTracker.listeners.delete(onUpdate);
                if (id !== null && typeof global.clearInterval === "function") global.clearInterval(id);
            };
        }, []);
        const ui = reviewUI();
        const theme = useThemed("onlineRowBg", c => ({bg:c.CARD_BACKGROUND_DEFAULT || "#2b2d31"}));
        if (!React || !RN) return null;
        const on = enabled("onlineTime"), Group = ui.TableRowGroup || RN.View, Switch = ui.TableSwitchRow;
        const now = Date.now();
        const uStore = userStore || inspectedExport(/*__MOD_USER_STORE__*/1389, "default");
        const userName = uid => {
            try {
                const u = uStore && typeof uStore.getUser === "function" ? uStore.getUser(uid) : null;
                if (u) return u.globalName || u.global_name || u.username || uid;
            } catch (_) {}
            return uid;
        };
        const rows = [], recent = [];
        if (on) {
            onlineTracker.users.forEach((entry, uid) => {
                if (!onlineTimeIsTracked(uid)) return;
                rows.push({uid, name:userName(uid), entry, dur:now - entry.sessionSince});
            });
            rows.sort((a, b) => b.dur - a.dur);
            onlineTracker.lastSeen.forEach((info, uid) => {
                if (!onlineTimeIsTracked(uid)) return;
                recent.push({uid, name:userName(uid), info});
            });
            recent.sort((a, b) => b.info.at - a.info.at);
        }
        const visible = rows.slice(0, 25), visibleRecent = recent.slice(0, 10);
        const count = rows.length;
        const statusTitle = pl(count, "{n} person online", "{n} people online");
        const statusBody = settings.onlineTimeFriendsOnly
            ? tr("Tracking your friends while Discord is running.")
            : tr("Tracking users Discord sends while running.");
        return settingsBody(ui, [
            !on ? offCard("status", bcIcon(/*__MOD_ICON_CLOCK__*/5980, "ClockIcon"), "onlineTime")
                : BettercordStatusCard({key:"status", title:statusTitle, body:statusBody, IconComponent:bcIcon(/*__MOD_ICON_CLOCK__*/5980, "ClockIcon"), accent:count > 0}),
            el(Group, {key:"opts", title:tr("Tracking")},
                switchRow(Switch, "onlineTimeFriendsOnly", "Friends only", "Only track and show durations for your added friends."),
                switchRow(Switch, "onlineTimeProfile", "Show on profiles", "Adds an online duration card beneath the note on profiles."),
                switchRow(Switch, "onlineTimeShowStatus", "Track status changes", "Times Idle and Do Not Disturb separately from total online time.")),
            on && visible.length && ui.TableRow ? el(Group, {key:"list", title:tr("Currently online")},
                visible.map(item => {
                    const extra = onlineTimeBreakdown(item.entry, now);
                    const sub = extra ? onlineTimeLabel(item.entry, now) + " \u2022 " + extra : onlineTimeLabel(item.entry, now);
                    return el(ui.TableRow, {
                        key:item.uid,
                        label:item.name,
                        subLabel:sub,
                        icon:el(RN.View, {style:{marginHorizontal:6}}, onlineTimeStatusGlyph(item.entry.status, 10, theme.bg))
                    });
                })) : null,
            on && visibleRecent.length && ui.TableRow ? el(Group, {key:"offline", title:tr("Recently offline")},
                visibleRecent.map(item => {
                    const label = tr("Offline / Invisible \u00b7 {time} ago", {time:onlineTimeFmt(now - item.info.at)});
                    const sub = item.info.sessionMs >= 60000
                        ? label + " \u2022 " + tr("Was {status} for {time}", {status:onlineTimeStatusWord(item.info.lastStatus), time:onlineTimeFmt(item.info.sessionMs) + (item.info.exact ? "" : "+")})
                        : label;
                    return el(ui.TableRow, {
                        key:"off:" + item.uid,
                        label:item.name,
                        subLabel:sub,
                        icon:el(RN.View, {style:{marginHorizontal:6}}, onlineTimeStatusGlyph("offline", 10, theme.bg))
                    });
                })) : null,
            footnote("onlineNote", "Discord doesn't send when someone came online or whether they're Invisible, so timers start when Discord sees them (\"+\" means already online) and Invisible appears as Offline / Invisible.")]);
    }
    // === END CUSTOM OVERLAY ===
