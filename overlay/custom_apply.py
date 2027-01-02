#!/usr/bin/env python3
"""Apply our 4 custom additions onto a clean Kevz-ozz/Bettercord-Patches checkout.

Usage:
  python3 overlay/custom_apply.py /path/to/clean-bettercord-checkout [--repo owner/name]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

OVERLAY_ROOT = Path(__file__).resolve().parent
ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64", "x86")

# Fallback module IDs verified specifically for Discord 359.24 - Stable (when absent from module-map.md).
VERIFIED_359_24_FALLBACKS = {
    "USER_SETTINGS_VOICE_PROCESSING": 14493,
    "NOISE_SUPPRESSION_KRISP_SETTING": 17438,
    "ICON_PHONE": 12615,
    "TABLE_ROW_ARROW": 6870,
}


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"[overlay] Anchor mismatch for {label}: expected 1 hit, found {count}")
    return text.replace(old, new, 1)


def read_module_map(bc: Path) -> dict[str, int]:
    mm_path = bc / "scripts/hbc/module-map.md"
    if not mm_path.is_file():
        raise SystemExit("[overlay] Missing scripts/hbc/module-map.md in upstream checkout")
    mm = mm_path.read_text(encoding="utf-8")
    # Parse table rows: | 1389 | `stores/UserStore.tsx` | ... |
    by_path: dict[str, int] = {}
    for line in mm.splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|\s*`([^`]+)`\s*\|", line)
        if m:
            by_path[m.group(2)] = int(m.group(1))
    return by_path


def resolve_modules(bc: Path, discord_version: str) -> dict[str, int]:
    by_path = read_module_map(bc)
    init_js = (bc / "patches/src/main/js/70_activate_init.js").read_text(encoding="utf-8")
    core_js = (bc / "patches/src/main/js/00_core.js").read_text(encoding="utf-8")

    # FluxDispatcher is always wired directly in 70_activate_init.js inside debugLogReady / activatePlugins.
    m_disp = re.search(r'const dispatcher = inspectedExport\((\d+), "default"\);', core_js)
    if not m_disp:
        raise SystemExit("[overlay] Could not resolve FluxDispatcher ID from 00_core.js")

    # UserProfileNote & VoicePanelVoiceControlsButtons & CallIdleManager
    def find_path(needle: str, exact: bool = False) -> int | None:
        for path, mid in by_path.items():
            if (path == needle) if exact else (needle in path):
                return mid
        return None

    required_from_map = {
        "USER_STORE": ("stores/UserStore.tsx", True),
        "MEDIA_ENGINE": ("stores/MediaEngineStore.tsx", True),
        "RELATIONSHIP_STORE": ("stores/RelationshipStore.tsx", True),
        "VOICE_STATE": ("stores/VoiceStateStore.tsx", True),
        "RTC_CONNECTION_STORE": ("stores/RTCConnectionStore.tsx", True),
        "AUTH_STORE": ("stores/AuthenticationStore.tsx", True),
        "FOREGROUND_SERVICE_MANAGER": ("modules/foreground_service/mobile/ForegroundServiceManager.android.tsx", True),
        "AUDIO_ACTIONS": ("actions/AudioActionCreators.tsx", True),
        "PRESENCE_STORE": ("stores/PresenceStore.tsx", True),
        "TEXT": ("design/components/Text/native/Text.tsx", True),
        "TABLE_ROW": ("design/components/TableRow/native/TableRow.native.tsx", True),
        "TABLE_ROW_ICON": ("design/components/TableRow/native/TableRowIcon.native.tsx", True),
        "TABLE_RADIO_GROUP": ("design/components/TableRow/native/TableRadioGroup.native.tsx", True),
        "TABLE_RADIO_ROW": ("design/components/TableRow/native/TableRadioRow.native.tsx", True),
        "ICON_MIC": ("design/components/Icon/native/redesign/generated/MicrophoneIcon.tsx", True),
        "ICON_CLOCK": ("design/components/Icon/native/redesign/generated/ClockIcon.tsx", True),
        "ICON_CLIPBOARD": ("design/components/Icon/native/redesign/generated/ClipboardListIcon.tsx", True),
        "ICON_SHIELD": ("design/components/Icon/native/redesign/generated/ShieldIcon.tsx", True),
        "ICON_INFO": ("design/components/Icon/native/redesign/generated/CircleInformationIcon.tsx", True),
        "ICON_HEADPHONES": ("design/components/Icon/native/redesign/generated/HeadphonesIcon.tsx", True),
        "USER_PROFILE_NOTE": ("modules/user_profile/native/UserProfileNote.tsx", True),
        "VOICE_CONTROLS_BUTTONS": ("modules/voice_panel/native/controls/VoicePanelVoiceControlsButtons.tsx", True),
        "CALL_IDLE_MANAGER": ("modules/voice_calls/CallIdleManager.tsx", True),
    }

    mods: dict[str, int] = {"FLUX_DISPATCHER": int(m_disp.group(1))}
    missing: list[str] = []
    for key, (path, exact) in required_from_map.items():
        mid = find_path(path, exact=exact)
        if mid is None:
            missing.append(f"{key} ({path})")
        else:
            mods[key] = mid

    # Optional module-map entries (present after future upstream additions; verified fallback for 359.24 only).
    optional_paths = {
        "USER_SETTINGS_VOICE_PROCESSING": "modules/user_settings/voice/native/UserSettingsVoiceProcessing.tsx",
        "NOISE_SUPPRESSION_KRISP_SETTING": "modules/user_settings/defs/native/NoiseSuppressionKrispSetting.tsx",
        "ICON_PHONE": "design/components/Icon/native/redesign/generated/PhoneIcon.tsx",
        "TABLE_ROW_ARROW": "design/components/TableRow/native/TableRowArrow.native.tsx",
    }
    for key, path in optional_paths.items():
        mid = find_path(path, exact=True)
        if mid is not None:
            mods[key] = mid
        elif discord_version == "359.24":
            mods[key] = VERIFIED_359_24_FALLBACKS[key]
        else:
            missing.append(f"{key} ({path}) — not in module-map.md and Discord version is {discord_version} != 359.24")

    # Sanity-check that Bettercord still activates VOICE_CONTROLS_BUTTONS, USER_PROFILE_NOTE, CALL_IDLE_MANAGER.
    for mod_key in ("VOICE_CONTROLS_BUTTONS", "USER_PROFILE_NOTE", "CALL_IDLE_MANAGER"):
        if f"case {mods[mod_key]}:" not in init_js:
            missing.append(f"case {mods[mod_key]}: missing in 70_activate_init.js ({mod_key})")

    if missing:
        raise SystemExit("[overlay] Could not resolve required Metro modules:\n  - " + "\n  - ".join(missing))
    return mods


def check_upstream_slots(bc: Path) -> None:
    """Abort cleanly if upstream Bettercord claimed our FileModule bridge methods or conflicting patch names."""
    kt_dir = bc / "patches/src/main/kotlin"
    for kt in sorted(kt_dir.rglob("*.kt")):
        text = kt.read_text(encoding="utf-8")
        for forbidden in ('name = "readFile"', 'name = "saveFileToGallery"'):
            if forbidden in text:
                raise SystemExit(f"[overlay] Upstream {kt.relative_to(bc)} already hooks {forbidden}")
        for name in ('"Keep calls alive & low power"', '"RNNoise noise suppression"', '"Online duration"'):
            if name in text:
                raise SystemExit(f"[overlay] Upstream {kt.relative_to(bc)} already defines patch {name}")


def copy_extensions_and_libs(bc: Path) -> None:
    # 1. Upgraded Handsfree.kt (BT icon fix + Change Audio Input mic selector)
    src_hf = OVERLAY_ROOT / "extensions/audio/src/main/kotlin/app/bettercord/audio/Handsfree.kt"
    dst_hf = bc / "extensions/audio/src/main/kotlin/app/bettercord/audio/Handsfree.kt"
    shutil.copy2(src_hf, dst_hf)

    # 2. CallPower extension
    src_cp = OVERLAY_ROOT / "extensions/power/src/main/kotlin/app/bettercord/power/CallPower.kt"
    dst_cp = bc / "extensions/power/src/main/kotlin/app/bettercord/power/CallPower.kt"
    dst_cp.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_cp, dst_cp)

    # 3. RNNoise extension
    src_rn = OVERLAY_ROOT / "extensions/rnnoise/src/main/kotlin/app/bettercord/rnnoise/Rnnoise.kt"
    dst_rn = bc / "extensions/rnnoise/src/main/kotlin/app/bettercord/rnnoise/Rnnoise.kt"
    dst_rn.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_rn, dst_rn)

    # 4. Compiled 16 KB page-aligned native RNNoise libraries
    for abi in ABIS:
        src_so = OVERLAY_ROOT / f"resources/rnnoise/{abi}/libbc_rnnoise.so"
        if not src_so.is_file():
            raise SystemExit(f"[overlay] Missing compiled {src_so}")
        dst_so = bc / f"patches/src/main/resources/bettercord/rnnoise/{abi}/libbc_rnnoise.so"
        dst_so.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_so, dst_so)


def patch_i18n(bc: Path) -> None:
    extras_all = json.loads((OVERLAY_ROOT / "i18n_extras.json").read_text(encoding="utf-8"))
    i18n_dir = bc / "patches/src/main/resources/bettercord/i18n"
    codes = [ln.strip() for ln in (i18n_dir / "index.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
    for code in codes:
        if code not in extras_all:
            raise SystemExit(f"[overlay] i18n_extras.json missing language {code}")
        pack_path = i18n_dir / f"{code}.json"
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
        strings = pack["strings"]
        for k, v in extras_all[code].items():
            if k not in strings:
                strings[k] = v
        pack_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def patch_kotlin(bc: Path) -> None:
    dp = bc / "patches/src/main/kotlin/app/bettercord/patches/DiscordPatches.kt"
    s = dp.read_text(encoding="utf-8")

    # Add onlineTime to recommendedDefaults and pluginCategories
    s = replace_once(
        s,
        '    "translate", "translateOutgoing"\n)',
        '    "translate", "translateOutgoing",\n    "onlineTime"\n)',
        "recommendedDefaults onlineTime",
    )
    s = replace_once(
        s,
        '    "platformSpoof" to ACCOUNT_RISK,',
        '    "onlineTime" to SERVERS_PROFILES,\n    "platformSpoof" to ACCOUNT_RISK,',
        "pluginCategories onlineTime",
    )

    # Upgrade keepBluetoothAudioClear with BT output icon fix + mic selector (derived dynamically from HANDSFREE_SITES!)
    old_hf_block = '''@Suppress("unused")
val keepBluetoothAudioClear = bytecodePatch(
    name = "Keep Bluetooth audio clear in calls",
    description = "Headphones stay in music quality in calls. Your phone's mic picks up your voice.",
    default = false,
) {
    compatibleWith(discord)
    section(VOICE_MEDIA)
    dependsOn(bettercordSettings)
    extendWith("extensions/audio.mpe")
    execute {
        additionalSelections += "noHandsfree"
        for (site in HANDSFREE_SITES) {
            val method = Fingerprint(definingClass = site.owner, name = site.name, parameters = site.parameters).method
            val count = keepBluetoothA2dp(method)
            if (count != site.calls) throw PatchException("${site.owner}->${site.name}: $count hands-free calls, expected ${site.calls}")
        }
        readHandsfreeContext(Fingerprint(
            definingClass = "Lcom/discord/MainApplication;",
            name = "onCreate",
            returnType = "V",
            parameters = listOf()
        ).method)
    }
}'''

    new_hf_block = '''private const val WEBRTC_AUDIO_RECORD = "Lorg/webrtc/audio/WebRtcAudioRecord;"

private fun findMethodCalling(
    classDef: com.android.tools.smali.dexlib2.iface.ClassDef,
    targetClass: String,
    targetName: String,
    paramCount: Int? = null,
    returnType: String? = null
): com.android.tools.smali.dexlib2.iface.Method {
    val matches = classDef.methods.filter { m ->
        (paramCount == null || m.parameterTypes.size == paramCount) &&
            (returnType == null || m.returnType == returnType) &&
            (m.implementation?.instructions?.any { ins ->
                val ref = (ins as? ReferenceInstruction)?.reference as? com.android.tools.smali.dexlib2.iface.reference.MethodReference
                ref != null && ref.definingClass == targetClass && ref.name == targetName
            } == true)
    }
    if (matches.size != 1)
        throw PatchException("${classDef.type}: found ${matches.size} methods calling $targetClass->$targetName (expected 1)")
    return matches[0]
}

internal fun hookEffectiveAudioDevice(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    val code = method.implementation?.instructions?.toList() ?: throw PatchException("getEffectiveAudioDevice has no code")
    var count = 0
    for ((i, instruction) in code.withIndex()) {
        if (instruction.opcode != Opcode.INVOKE_VIRTUAL) continue
        val ref = (instruction as ReferenceInstruction).reference as com.android.tools.smali.dexlib2.iface.reference.MethodReference
        if (ref.definingClass != AUDIO_MANAGER || ref.name != "getCommunicationDevice" || ref.parameterTypes.isNotEmpty()) continue
        val five = instruction as com.android.tools.smali.dexlib2.iface.instruction.FiveRegisterInstruction
        if (five.registerC > 15) throw PatchException("getEffectiveAudioDevice: AudioManager uses a high register")
        method.replaceInstruction(i, "invoke-static {v${five.registerC}}, $HANDSFREE->getCommunicationDevice(${AUDIO_MANAGER})Landroid/media/AudioDeviceInfo;")
        count++
    }
    if (count != 1) throw PatchException("${method.definingClass}->${method.name}: $count getCommunicationDevice calls, expected 1")
}

internal fun hookSetActiveEmit(
    method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod,
    emitOwner: String,
    emitName: String
) {
    val code = method.implementation?.instructions?.toList() ?: throw PatchException("setActiveAudioDevice has no code")
    val retIdx = code.indexOfLast { it.opcode == Opcode.RETURN || it.opcode == Opcode.RETURN_VOID }
    if (retIdx < 0) throw PatchException("${method.definingClass}->${method.name} has no return instruction")
    method.addInstructions(retIdx, "invoke-direct/range {p0 .. p0}, $emitOwner->$emitName()V")
}

internal fun hookLegacyBluetoothActive(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    val code = method.implementation?.instructions?.toList() ?: throw PatchException("getActiveAudioDevice has no code")
    var count = 0
    for ((i, instruction) in code.withIndex()) {
        if (instruction.opcode != Opcode.INVOKE_VIRTUAL) continue
        val ref = (instruction as ReferenceInstruction).reference as com.android.tools.smali.dexlib2.iface.reference.MethodReference
        if (ref.definingClass != AUDIO_MANAGER || ref.name != "isBluetoothScoOn" || ref.parameterTypes.isNotEmpty()) continue
        val five = instruction as com.android.tools.smali.dexlib2.iface.instruction.FiveRegisterInstruction
        if (five.registerC > 15) throw PatchException("getActiveAudioDevice: AudioManager uses a high register")
        method.replaceInstruction(i, "invoke-static {v${five.registerC}}, $HANDSFREE->isBluetoothScoOn(${AUDIO_MANAGER})Z")
        count++
    }
    if (count != 1) throw PatchException("${method.definingClass}->${method.name}: $count isBluetoothScoOn calls, expected 1")
}

internal fun hookLegacySelectDevice(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.size != 1 || method.returnType != "V" || (method.implementation?.registerCount ?: 0) - 2 < 1)
        throw PatchException("${method.definingClass}->${method.name}(SimpleDeviceType) ABI changed")
    method.addInstructions(0, """
        invoke-virtual {p1}, Ljava/lang/Enum;->ordinal()I
        move-result v0
        invoke-static {v0}, $HANDSFREE->noteSimpleDevice(I)V
    """.trimIndent())
}

internal fun hookAudioStartRecording(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.isNotEmpty() || method.returnType != "Z")
        throw PatchException("WebRtcAudioRecord.startRecording ABI changed")
    method.addInstructions(0, "invoke-static/range {p0 .. p0}, $HANDSFREE->onStartRecording(Ljava/lang/Object;)V")
}

internal fun hookAudioStopRecording(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.isNotEmpty() || method.returnType != "Z")
        throw PatchException("WebRtcAudioRecord.stopRecording ABI changed")
    method.addInstructions(0, "invoke-static {}, $HANDSFREE->onStopRecording()V")
}

internal fun audioBridge(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.map { it.toString() } != listOf("Ljava/lang/String;", "Ljava/lang/String;", PROMISE) ||
        method.returnType != "V" || (method.implementation?.registerCount ?: 0) - 4 < 2)
        throw PatchException("FileModule.readFile ABI changed")
    requireUnpatched(method, "bettercord-")
    requireLowRegisters(method)
    method.addInstructions(0, """
        const-string v0, "bettercord-audio-v1:"
        invoke-virtual {p1, v0}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
        move-result v0
        if-eqz v0, :bc_read_file
        invoke-static {p1, p2, p3}, $HANDSFREE->dispatch(Ljava/lang/String;Ljava/lang/String;$PROMISE)Z
        move-result v1
        if-eqz v1, :bc_read_file
        return-void
        :bc_read_file
        nop
    """.trimIndent())
}

@Suppress("unused")
val keepBluetoothAudioClear = bytecodePatch(
    name = "Keep Bluetooth audio clear in calls",
    description = "Headphones stay in music quality in calls. Fixes Bluetooth output status and lets you pick your microphone.",
    default = true,
) {
    compatibleWith(discord)
    section(VOICE_MEDIA)
    dependsOn(bettercordSettings)
    extendWith("extensions/audio.mpe")
    execute {
        additionalSelections += "noHandsfree"
        for (site in HANDSFREE_SITES) {
            val method = Fingerprint(definingClass = site.owner, name = site.name, parameters = site.parameters).method
            val count = keepBluetoothA2dp(method)
            if (count != site.calls) throw PatchException("${site.owner}->${site.name}: $count hands-free calls, expected ${site.calls}")
        }
        // Derive DiscordAudioManager (API <33) and DiscordAudioManager2 (API 33+) directly from HANDSFREE_SITES
        // so this overlay keeps working when R8 renames those classes on future Discord releases.
        val dm2Site = HANDSFREE_SITES.firstOrNull { it.parameters == listOf("Landroid/media/AudioDeviceInfo;") }
            ?: throw PatchException("HANDSFREE_SITES missing setCommunicationDevice site")
        val dm1Site = HANDSFREE_SITES.firstOrNull {
            it.owner != dm2Site.owner && it.parameters.size == 1 && it.parameters[0] != "Z" && it.parameters[0] != "[Landroid/media/AudioDeviceInfo;"
        } ?: throw PatchException("HANDSFREE_SITES missing legacy SimpleDeviceType site")

        val dm2Class = mutableClassDefBy(dm2Site.owner)
        val dm2GetEff = findMethodCalling(dm2Class, AUDIO_MANAGER, "getCommunicationDevice", paramCount = 0)
        hookEffectiveAudioDevice(dm2Class.methods.first { it.name == dm2GetEff.name && it.parameterTypes.size == dm2GetEff.parameterTypes.size })
        val dm2Emit = findMethodCalling(dm2Class, dm2Site.owner, dm2GetEff.name, paramCount = 0, returnType = "V")
        val dm2SetActive = findMethodCalling(dm2Class, dm2Site.owner, dm2Site.name, paramCount = 1, returnType = "Z")
        hookSetActiveEmit(
            dm2Class.methods.first { it.name == dm2SetActive.name && it.parameterTypes.map { p -> p.toString() } == dm2SetActive.parameterTypes.map { p -> p.toString() } },
            dm2Site.owner,
            dm2Emit.name
        )

        val dm1Class = mutableClassDefBy(dm1Site.owner)
        val dm1GetActive = findMethodCalling(dm1Class, AUDIO_MANAGER, "isBluetoothScoOn", paramCount = 0)
        hookLegacyBluetoothActive(dm1Class.methods.first { it.name == dm1GetActive.name && it.parameterTypes.size == dm1GetActive.parameterTypes.size })
        hookLegacySelectDevice(Fingerprint(definingClass = dm1Site.owner, name = dm1Site.name, parameters = dm1Site.parameters).method)

        hookAudioStartRecording(Fingerprint(
            definingClass = WEBRTC_AUDIO_RECORD,
            name = "startRecording",
            returnType = "Z",
            parameters = listOf()
        ).method)
        hookAudioStopRecording(Fingerprint(
            definingClass = WEBRTC_AUDIO_RECORD,
            name = "stopRecording",
            returnType = "Z",
            parameters = listOf()
        ).method)
        audioBridge(Fingerprint(
            definingClass = FILE_MODULE,
            name = "readFile",
            returnType = "V",
            parameters = listOf("Ljava/lang/String;", "Ljava/lang/String;", PROMISE)
        ).method)
        readHandsfreeContext(Fingerprint(
            definingClass = "Lcom/discord/MainApplication;",
            name = "onCreate",
            returnType = "V",
            parameters = listOf()
        ).method)
    }
}

internal const val CALL_POWER = "Lapp/bettercord/power/CallPower;"
internal const val FOREGROUND_SERVICE = "Lcom/discord/foreground_service/ForegroundService;"

internal fun powerBridge(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.map { it.toString() } != listOf("Ljava/lang/String;", "Ljava/lang/String;", "Ljava/lang/String;", PROMISE) ||
        method.returnType != "V" || (method.implementation?.registerCount ?: 0) - 5 < 2)
        throw PatchException("FileModule.saveFileToGallery ABI changed")
    requireUnpatched(method, "bettercord-")
    requireLowRegisters(method)
    method.addInstructions(0, """
        const-string v0, "bettercord-power-v1:"
        invoke-virtual {p1, v0}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
        move-result v0
        if-eqz v0, :bc_save_gallery
        invoke-static {p1, p2, p4}, $CALL_POWER->dispatch(Ljava/lang/String;Ljava/lang/String;$PROMISE)Z
        move-result v1
        if-eqz v1, :bc_save_gallery
        return-void
        :bc_save_gallery
        nop
    """.trimIndent())
}

internal fun hookWakelocksAcquire(method: app.morphe.patcher.util.proxy.mutableTypes.MutableMethod) {
    if (method.parameterTypes.map { it.toString() } != listOf(FOREGROUND_SERVICE, "Z") ||
        method.returnType != "V" || (method.implementation?.registerCount ?: 0) - 3 < 1)
        throw PatchException("Wakelocks acquire ABI changed: ${method.definingClass}->${method.name}")
    method.addInstructions(0, """
        invoke-static {p1}, $CALL_POWER->onAcquire(Landroid/content/Context;)Z
        move-result v0
        if-eqz v0, :bc_wl_acquire
        return-void
        :bc_wl_acquire
        nop
    """.trimIndent())
}

@Suppress("unused")
val keepCallsAliveLowPower = bytecodePatch(
    name = "Keep calls alive & low power",
    description = "Keeps calls connected while your phone sleeps and cuts battery use by pausing video decoding.",
    default = true,
) {
    compatibleWith(discord)
    section(VOICE_MEDIA)
    dependsOn(bettercordSettings)
    extendWith("extensions/power.mpe")
    execute {
        selectRuntimeFeature("callSleep")
        val onStart = Fingerprint(
            definingClass = FOREGROUND_SERVICE,
            name = "onStartCommand",
            returnType = "I",
            parameters = listOf("Landroid/content/Intent;", "I", "I")
        ).method
        val wlCalls = onStart.implementation?.instructions?.mapNotNull { ins ->
            val ref = (ins as? ReferenceInstruction)?.reference as? com.android.tools.smali.dexlib2.iface.reference.MethodReference
            if (ref != null && ref.returnType == "V" && ref.parameterTypes.map { it.toString() } == listOf(FOREGROUND_SERVICE, "Z")) ref else null
        }?.distinctBy { "${it.definingClass}->${it.name}" }.orEmpty()
        if (wlCalls.size != 1)
            throw PatchException("ForegroundService.onStartCommand: found ${wlCalls.size} wakelock acquire calls (expected 1)")
        val wlRef = wlCalls[0]
        val wlMethod = Fingerprint(
            definingClass = wlRef.definingClass,
            name = wlRef.name,
            returnType = "V",
            parameters = listOf(FOREGROUND_SERVICE, "Z")
        ).method
        val hasWifi = wlMethod.implementation?.instructions?.any { ins ->
            ((ins as? ReferenceInstruction)?.reference as? com.android.tools.smali.dexlib2.iface.reference.MethodReference)
                ?.let { it.definingClass == "Landroid/net/wifi/WifiManager;" && it.name == "createWifiLock" } == true
        } == true
        val hasWake = wlMethod.implementation?.instructions?.any { ins ->
            ((ins as? ReferenceInstruction)?.reference as? com.android.tools.smali.dexlib2.iface.reference.MethodReference)
                ?.let { it.definingClass == "Landroid/os/PowerManager;" && it.name == "newWakeLock" } == true
        } == true
        if (!hasWifi || !hasWake)
            throw PatchException("${wlRef.definingClass}->${wlRef.name} no longer manages WifiLock + WakeLock")
        hookWakelocksAcquire(wlMethod)

        val onDestroy = Fingerprint(
            definingClass = FOREGROUND_SERVICE,
            name = "onDestroy",
            returnType = "V",
            parameters = listOf()
        ).method
        onDestroy.addInstructions(0, "invoke-static {}, $CALL_POWER->onRelease()V")

        powerBridge(Fingerprint(
            definingClass = FILE_MODULE,
            name = "saveFileToGallery",
            returnType = "V",
            parameters = listOf("Ljava/lang/String;", "Ljava/lang/String;", "Ljava/lang/String;", PROMISE)
        ).method)
        insertAfterAppInit(Fingerprint(
            definingClass = "Lcom/discord/MainApplication;",
            name = "onCreate",
            returnType = "V",
            parameters = listOf()
        ).method, "invoke-static {p0}, $CALL_POWER->init(Landroid/content/Context;)V")
    }
}

internal const val RNNOISE = "Lapp/bettercord/rnnoise/Rnnoise;"
internal val RNNOISE_ABIS = listOf("arm64-v8a", "armeabi-v7a", "x86_64", "x86")

internal val rnnoiseNativeLibs = rawResourcePatch {
    execute {
        var added = 0
        for (abi in RNNOISE_ABIS) {
            if (!get("lib/$abi/libdiscord.so", false).exists()) continue
            val bytes = object {}.javaClass.getResourceAsStream("/bettercord/rnnoise/$abi/libbc_rnnoise.so")
                ?.use { it.readBytes() }
                ?: throw PatchException("Missing RNNoise native library for $abi in bundle")
            val out = get("lib/$abi/libbc_rnnoise.so", false)
            out.parentFile.mkdirs()
            out.writeBytes(bytes)
            added++
        }
        if (added == 0) throw PatchException("Target APK has no supported native ABI directory for RNNoise")
    }
}

@Suppress("unused")
val rnnoiseSuppression = bytecodePatch(
    name = "RNNoise noise suppression",
    description = "Suppresses background noise in calls using the open-source RNNoise neural network. Works offline on all Android phones.",
    default = true,
) {
    compatibleWith(discord)
    section(VOICE_MEDIA)
    dependsOn(bettercordSettings, rnnoiseNativeLibs)
    extendWith("extensions/rnnoise.mpe")
    execute {
        selectRuntimeFeature("rnnoise")
        val wrClass = mutableClassDefBy(WEBRTC_AUDIO_RECORD)
        val bridge = wrClass.methods.filter { m ->
            m.returnType == "V" &&
                m.parameterTypes.map { it.toString() } == listOf(WEBRTC_AUDIO_RECORD, "J", "I", "J") &&
                (m.implementation?.instructions?.firstOrNull()?.let { ins ->
                    (ins as? ReferenceInstruction)?.reference?.toString() == "${WEBRTC_AUDIO_RECORD}->nativeDataIsRecorded(JIJ)V"
                } == true)
        }
        if (bridge.size != 1)
            throw PatchException("WebRtcAudioRecord: found ${bridge.size} nativeDataIsRecorded bridges (expected 1)")
        bridge[0].addInstructions(0, "invoke-static {p0, p3}, $RNNOISE->process(Ljava/lang/Object;I)V")
        insertAfterAppInit(Fingerprint(
            definingClass = "Lcom/discord/MainApplication;",
            name = "onCreate",
            returnType = "V",
            parameters = listOf()
        ).method, "invoke-static {p0}, $RNNOISE->init(Landroid/content/Context;)V")
    }
}

@Suppress("unused")
val onlineDuration = bundledPlugin(
    "onlineTime",
    "Online duration",
    "Shows how long your friends have been online or idle while Discord is running."
)'''

    s = replace_once(s, old_hf_block, new_hf_block, "keepBluetoothAudioClear block")
    dp.write_text(s, encoding="utf-8")


def patch_js(bc: Path, mods: dict[str, int]) -> None:
    core_path = bc / "patches/src/main/js/00_core.js"
    core = core_path.read_text(encoding="utf-8")

    # 1. Module selections
    sel_old = '    if (features.fakeDeafen) selectModules(['
    sel_add = (
        f'    if (features.noHandsfree) selectModules([{mods["VOICE_CONTROLS_BUTTONS"]}, {mods["TABLE_ROW"]}, {mods["TABLE_ROW_ICON"]}, {mods["TABLE_ROW_ARROW"]}, {mods["TABLE_RADIO_GROUP"]}, {mods["TABLE_RADIO_ROW"]}, {mods["TEXT"]}, {mods["ICON_MIC"]}, {mods["ICON_HEADPHONES"]}]);\n'
        f'    if (features.rnnoise) selectModules([{mods["USER_SETTINGS_VOICE_PROCESSING"]}, {mods["NOISE_SUPPRESSION_KRISP_SETTING"]}, {mods["MEDIA_ENGINE"]}, {mods["AUDIO_ACTIONS"]}, {mods["TABLE_RADIO_GROUP"]}, {mods["TABLE_RADIO_ROW"]}, {mods["TEXT"]}, {mods["ICON_MIC"]}]);\n'
        f'    if (features.callSleep) selectModules([{mods["FLUX_DISPATCHER"]}, {mods["USER_STORE"]}, {mods["MEDIA_ENGINE"]}, {mods["AUDIO_ACTIONS"]}, {mods["VOICE_STATE"]}, {mods["CALL_IDLE_MANAGER"]}, {mods["ICON_PHONE"]}, {mods["ICON_SHIELD"]}, {mods["ICON_INFO"]}, {mods["ICON_CLIPBOARD"]}]);\n'
        f'    if (features.onlineTime) selectModules([{mods["FLUX_DISPATCHER"]}, {mods["USER_STORE"]}, {mods["RELATIONSHIP_STORE"]}, {mods["PRESENCE_STORE"]}, {mods["USER_PROFILE_NOTE"]}, {mods["TEXT"]}, {mods["ICON_CLOCK"]}]);\n'
    )
    core = replace_once(core, sel_old, sel_add + sel_old, "00_core selectModules")

    # 2. Settings + defaultSettings()
    core = replace_once(
        core,
        'noHandsfree:false, voiceOptions:false,',
        'noHandsfree:false, micInput:"auto", rnnoise:false, rnnoiseMix:100, rnnoiseVad:0, callSleep:false, callSleepMode:"sleep", callSleepWifiLock:true, callSleepNoIdle:true, callSleepPauseVideo:true, callSleepPauseCamera:false, onlineTime:false, onlineTimeFriendsOnly:true, onlineTimeProfile:true, onlineTimeShowStatus:true, voiceOptions:false,',
        "00_core settings",
    )
    core = replace_once(
        core,
        'noHandsfree: false, voiceOptions: false,',
        'noHandsfree: false, micInput: "auto", rnnoise: false, rnnoiseMix: 100, rnnoiseVad: 0, callSleep: false, callSleepMode: "sleep", callSleepWifiLock: true, callSleepNoIdle: true, callSleepPauseVideo: true, callSleepPauseCamera: false, onlineTime: false, onlineTimeFriendsOnly: true, onlineTimeProfile: true, onlineTimeShowStatus: true, voiceOptions: false,',
        "00_core defaultSettings",
    )

    # 3. Restore validators
    core = replace_once(
        core,
        'key === "voiceOptionsOutput" && !VOICE_OUTPUTS.includes(value) ||',
        'key === "voiceOptionsOutput" && !VOICE_OUTPUTS.includes(value) || key === "callSleepMode" && !["sleep", "background"].includes(value) || key === "micInput" && !["auto", "phone", "wired", "bluetooth"].includes(value) ||',
        "00_core validator enum",
    )
    core = replace_once(
        core,
        'if (key === "voiceOptionsVolumeLevel" || key === "voiceOptionsSoundVolume") return brightness(value);',
        'if (key === "voiceOptionsVolumeLevel" || key === "voiceOptionsSoundVolume" || key === "rnnoiseMix" || key === "rnnoiseVad") return brightness(value);',
        "00_core validator pct",
    )

    # 4. setSetting handlers
    core = replace_once(
        core,
        '        if (key === "voiceOptionsOutput") {',
        '''        if (key === "callSleepMode") {
            if (!["sleep", "background"].includes(value)) return false;
            if (settings.callSleepMode === value && status.storage !== "loading" && status.storage !== "waiting") return true;
            settings.callSleepMode = value; dirty.add(key); save(); notify(key); later(() => callSleepSync("setting"), 0); return true;
        }
        if (key === "micInput") {
            if (!["auto", "phone", "wired", "bluetooth"].includes(value)) return false;
            if (settings.micInput === value && status.storage !== "loading" && status.storage !== "waiting") return true;
            settings.micInput = value; dirty.add(key); save(); notify(key); later(() => audioSetMic(value), 0); return true;
        }
        if (key === "voiceOptionsOutput") {''',
        "00_core setSetting enums",
    )
    core = replace_once(
        core,
        '        if (key === "voiceOptionsVolumeLevel" || key === "voiceOptionsSoundVolume") {',
        '        if (key === "voiceOptionsVolumeLevel" || key === "voiceOptionsSoundVolume" || key === "rnnoiseMix" || key === "rnnoiseVad") {',
        "00_core setSetting pct",
    )
    core = replace_once(
        core,
        '        if (features.keepScreenAwake && featureFor(key) === "keepScreenAwake") keepScreenAwakeSync();',
        '''        if (features.keepScreenAwake && featureFor(key) === "keepScreenAwake") keepScreenAwakeSync();
        if (features.callSleep && (key === "callSleep" || key === "callSleepWifiLock")) later(() => powerCall("sync", settings.callSleep ? (settings.callSleepWifiLock ? "on:1" : "on:0") : "off").then(applyCallPowerStatus).catch(err => callSleepLogErr("sync", err)), 0);
        if (features.callSleep && featureFor(key) === "callSleep") later(() => callSleepSync("setting"), 0);
        if (features.onlineTime && key === "onlineTime" && value) later(onlineTimeSeed, 0);
        if (features.onlineTime && key === "onlineTimeFriendsOnly") later(() => { if (value) onlineTimePrune(); else onlineTimeSeed(); }, 0);''',
        "00_core setSetting bool hooks",
    )

    # 5. featureFor
    core = replace_once(
        core,
        'key === "reviewWarning" ? "reviewDB" :',
        'key === "micInput" ? "noHandsfree" : /^rnnoise[A-Z]/.test(key) ? "rnnoise" : /^callSleep[A-Z]/.test(key) ? "callSleep" : /^onlineTime[A-Z]/.test(key) ? "onlineTime" : key === "reviewWarning" ? "reviewDB" :',
        "00_core featureFor",
    )

    # 6. FEATURE_ICONS & search keywords
    core = replace_once(
        core,
        f'noHandsfree:[{mods["ICON_HEADPHONES"]}, "HeadphonesIcon"],',
        f'noHandsfree:[{mods["ICON_HEADPHONES"]}, "HeadphonesIcon"], rnnoise:[{mods["ICON_MIC"]}, "MicrophoneIcon"], callSleep:[{mods["ICON_PHONE"]}, "PhoneIcon"], onlineTime:[{mods["ICON_CLOCK"]}, "ClockIcon"],',
        "00_core FEATURE_ICONS",
    )
    core = replace_once(
        core,
        'noHandsfree:["Bluetooth", "Headphones", "Hands-free", "Calls", "Voice channels", "Microphone"],',
        '''noHandsfree:["Bluetooth", "Headphones", "Hands-free", "Calls", "Voice channels", "Microphone"],
        rnnoise:["RNNoise", "Noise suppression", "Noise cancellation", "Background noise", "Microphone", "Voice quality", "Calls", "VAD", "Gate", "Offline", "Strength"],
        callSleep:["Sleep", "Low power", "Battery", "Screen off", "Keep alive", "Disconnect", "Call drop", "Wake lock", "Wi-Fi lock", "Idle", "Video pause", "Motorola", "BatteryCare"],
        onlineTime:["Online", "Duration", "How long", "Timer", "Since", "Status", "Idle", "DND", "Friends", "Last seen", "Presence", "Profile"],''',
        "00_core search keywords",
    )

    # 7. Settings rows: onlineTime under people; upgraded noHandsfree + rnnoise + callSleep under advanced
    core = replace_once(
        core,
        '        withOptions("people", "userNotif", "BETTERCORD_USERNOTIF",',
        '        withOptions("people", "onlineTime", "BETTERCORD_ONLINETIME", "Online duration", "Shows how long your friends have been online or idle while Discord is running.", "Online duration", OnlineTimeSettings);\n        withOptions("people", "userNotif", "BETTERCORD_USERNOTIF",',
        "00_core withOptions onlineTime",
    )
    core = replace_once(
        core,
        '        toggle("advanced", "noHandsfree", "Keep Bluetooth audio clear in calls", "Headphones stay in music quality in calls. Your phone\'s mic picks up your voice.");',
        '''        withOptions("advanced", "noHandsfree", "BETTERCORD_NOHANDSFREE", "Keep Bluetooth audio clear in calls", "Headphones stay in music quality in calls. Fixes Bluetooth output status and lets you pick your microphone.", "Bluetooth & mic", NoHandsfreeSettings);
        withOptions("advanced", "rnnoise", "BETTERCORD_RNNOISE", "RNNoise noise suppression", "Suppresses background noise in calls using the open-source RNNoise neural network. Works offline on all Android phones.", "RNNoise", RnnoiseSettings);
        withOptions("advanced", "callSleep", "BETTERCORD_CALLSLEEP", "Keep calls alive & low power", "Keeps calls connected while your phone sleeps and cuts battery use by pausing video decoding.", "Call sleep mode", CallSleepSettings);''',
        "00_core withOptions advanced",
    )

    # 8. Battery optimization: quiet extra call-stats actions in a Map + 60s background debugLog flush
    core = replace_once(
        core,
        'quiet:{count:0, since:0},',
        'quiet:new Map(),',
        "00_core debugLog.quiet Map",
    )
    core = replace_once(
        core,
        'const DLOG_QUIET_ACTIONS = new Set(["MEDIA_ENGINE_CONNECTION_STATS"]);',
        'const DLOG_QUIET_ACTIONS = new Set(["MEDIA_ENGINE_CONNECTION_STATS", "RTC_CONNECTION_LOSS_RATE", "RTC_CONNECTION_PING"]);',
        "00_core DLOG_QUIET_ACTIONS",
    )
    core = replace_once(
        core,
        '                    if (DLOG_QUIET_ACTIONS.has(action.type)) {\n'
        '                        const q = debugLog.quiet, now = Date.now();\n'
        '                        if (!q.count) q.since = now;\n'
        '                        if (++q.count >= 2 && now - q.since >= 60000) { dlog("D", "flux", action.type + " x" + q.count + " in the last " + dlogDuration(now - q.since) + " (counted, not written each time)"); q.count = 0; }\n'
        '                        return false;\n'
        '                    }',
        '                    if (DLOG_QUIET_ACTIONS.has(action.type)) {\n'
        '                        const now = Date.now();\n'
        '                        let q = debugLog.quiet.get(action.type);\n'
        '                        if (!q) { q = {count:0, since:now}; debugLog.quiet.set(action.type, q); }\n'
        '                        if (!q.count) q.since = now;\n'
        '                        if (++q.count >= 2 && now - q.since >= 60000) { dlog("D", "flux", action.type + " x" + q.count + " in the last " + dlogDuration(now - q.since) + " (counted, not written each time)"); q.count = 0; }\n'
        '                        return false;\n'
        '                    }',
        "00_core quiet action Map handler",
    )
    dlog_old = 'debugLogSchedule(level === "E" ? 400 : 5000);'
    dlog_new = 'debugLogSchedule(level === "E" ? 400 : (debugLog.state && debugLog.state !== "active" ? 60000 : 5000));'
    if core.count(dlog_old) != 2:
        raise SystemExit(f"[overlay] Anchor mismatch for 00_core debugLog background flush: expected 2 hits, found {core.count(dlog_old)}")
    core = core.replace(dlog_old, dlog_new)
    core_path.write_text(core, encoding="utf-8")

    # 9. Fix screenshareLaunchAndroid leak on disconnect/device switch, then inject custom_features.js
    feat_path = bc / "patches/src/main/js/40_features_a.js"
    feat = feat_path.read_text(encoding="utf-8")
    feat = replace_once(
        feat,
        '''                        if (evt.type === "STREAM_DELETE") {
                            later(() => screenshareClearBoot(fg), 300);
                            return;
                        }''',
        f'''                        if (evt.type === "STREAM_DELETE" || evt.type === "LOGOUT") {{
                            later(() => screenshareClearBoot(fg), 300);
                            return;
                        }}
                        if (evt.type === "RTC_CONNECTION_STATE" && evt.state === "DISCONNECTED") {{
                            later(() => {{
                                try {{
                                    const rtc = inspectedExport({mods["RTC_CONNECTION_STORE"]}, "default");
                                    if (!rtc || typeof rtc.getChannelId !== "function" || rtc.getChannelId() == null) screenshareClearBoot(fg);
                                }} catch (_) {{ screenshareClearBoot(fg); }}
                            }}, 300);
                            return;
                        }}
                        if (evt.type === "VOICE_CHANNEL_SELECT" && !evt.channelId) {{
                            later(() => screenshareClearBoot(fg), 300);
                            return;
                        }}''',
        "40_features_a screenshare disconnect handler",
    )
    feat = replace_once(
        feat,
        '''                    disp.subscribe("STREAM_CREATE", onStreamEvent);
                    disp.subscribe("STREAM_DELETE", onStreamEvent);
                    disp.subscribe("VOICE_STATE_UPDATES", onStreamEvent);
                    screenshareState.unsub = () => {
                        try { disp.unsubscribe("STREAM_CREATE", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("STREAM_DELETE", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("VOICE_STATE_UPDATES", onStreamEvent); } catch (_) { void _; }
                    };''',
        '''                    disp.subscribe("STREAM_CREATE", onStreamEvent);
                    disp.subscribe("STREAM_DELETE", onStreamEvent);
                    disp.subscribe("VOICE_STATE_UPDATES", onStreamEvent);
                    disp.subscribe("RTC_CONNECTION_STATE", onStreamEvent);
                    disp.subscribe("VOICE_CHANNEL_SELECT", onStreamEvent);
                    disp.subscribe("LOGOUT", onStreamEvent);
                    screenshareState.unsub = () => {
                        try { disp.unsubscribe("STREAM_CREATE", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("STREAM_DELETE", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("VOICE_STATE_UPDATES", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("RTC_CONNECTION_STATE", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("VOICE_CHANNEL_SELECT", onStreamEvent); } catch (_) { void _; }
                        try { disp.unsubscribe("LOGOUT", onStreamEvent); } catch (_) { void _; }
                    };''',
        "40_features_a screenshare disconnect subscribe",
    )
    custom_js = (OVERLAY_ROOT / "custom_features.js").read_text(encoding="utf-8")
    for k, mid in mods.items():
        custom_js = re.sub(rf"/\*__MOD_{k}__\*/\d+", str(mid), custom_js)
    if "/*__MOD_" in custom_js:
        leftover = re.findall(r"/\*__MOD_[A-Z0-9_]+__\*/", custom_js)
        raise SystemExit(f"[overlay] Unsubstituted module placeholders in custom_features.js: {leftover}")
    feat = replace_once(
        feat,
        '    // 53. Auto-Mute New Servers (autoMuteNewGuilds):',
        custom_js + '\n    // 53. Auto-Mute New Servers (autoMuteNewGuilds):',
        "40_features_a custom_features.js injection",
    )
    feat_path.write_text(feat, encoding="utf-8")

    # 10. Wire module activation & initFlux in 70_activate_init.js
    init_path = bc / "patches/src/main/js/70_activate_init.js"
    init = init_path.read_text(encoding="utf-8")
    vcb = mods["VOICE_CONTROLS_BUTTONS"]
    upn = mods["USER_PROFILE_NOTE"]
    cim = mods["CALL_IDLE_MANAGER"]
    uvp = mods["USER_SETTINGS_VOICE_PROCESSING"]
    nsk = mods["NOISE_SUPPRESSION_KRISP_SETTING"]
    fsm = mods["FOREGROUND_SERVICE_MANAGER"]
    disp = mods["FLUX_DISPATCHER"]

    init = replace_once(
        init,
        f'            case {fsm}: if ((features.quests || features.badges || features.userNotif || features.removedAlerts) && exports && exports.default) {{ bgKeepAlive.fg = exports.default; backgroundSync(); }} return exports;',
        f'            case {fsm}: if (exports && exports.default) {{ exports = callNotifHookFgs(exports); bgKeepAlive.fg = exports.default; if (features.quests || features.badges || features.userNotif || features.removedAlerts) backgroundSync(); }} return exports;',
        "70_activate_init ForegroundServiceManager hook",
    )
    init = replace_once(
        init,
        f'''            case {vcb}:
                if (features.fakeDeafen) exports = hookComponent(exports, fakeDeafSwitch, "DeafenSwitch");
                return features.betterVoicePanel ? hookComponent(exports, betterVoiceControl, "DeafenSwitch") : exports;''',
        f'''            case {vcb}:
                if (features.fakeDeafen) exports = hookComponent(exports, fakeDeafSwitch, "DeafenSwitch");
                if (features.betterVoicePanel) exports = hookComponent(exports, betterVoiceControl, "DeafenSwitch");
                return features.noHandsfree ? hookComponent(exports, audioInputRow, "AudioRouteButton") : exports;
            case {uvp}: return features.rnnoise ? replaceValue(exports, "VoiceProcessingOptions", BettercordNoiseSuppressionSection) : exports;
            case {nsk}: return features.rnnoise ? rnnoiseKrispSettingHook(exports) : exports;''',
        "70_activate_init voice controls + rnnoise",
    )
    init = replace_once(
        init,
        f'            case {upn}: return features.reviewDB ? hookComponent(exports, reviewNote) : exports;',
        f'''            case {upn}:
                if (features.reviewDB) exports = hookComponent(exports, reviewNote);
                return features.onlineTime ? hookComponent(exports, onlineTimeNote) : exports;''',
        "70_activate_init UserProfileNote onlineTime",
    )
    init = replace_once(
        init,
        f'            case {cim}: return features.noBandwidthKick ? noBandwidthKickHook(exports) : exports;',
        f'''            case {cim}:
                if (features.noBandwidthKick) exports = noBandwidthKickHook(exports);
                return features.callSleep ? callSleepIdleHook(exports) : exports;''',
        "70_activate_init CallIdleManager callSleep",
    )
    init = replace_once(
        init,
        '                    initFlux(features.keepScreenAwake, keepScreenAwakeInit);',
        '                    initFlux(features.keepScreenAwake, keepScreenAwakeInit);\n'
        '                    initFlux(true, callNotifInit);\n'
        '                    initFlux(features.callSleep, callSleepInit);\n'
        '                    initFlux(features.onlineTime, onlineTimeInit);',
        "70_activate_init initFlux",
    )
    # Add MODULE_TELEMETRY entries
    init = replace_once(
        init,
        f'        {disp}:["validUser"],',
        f'        {disp}:["validUser"], {uvp}:["rnnoise"], {nsk}:["rnnoise"],',
        "70_activate_init MODULE_TELEMETRY",
    )
    init_path.write_text(init, encoding="utf-8")


def patch_build_py(bc: Path, repo_slug: str) -> None:
    bp = bc / "scripts/build.py"
    s = bp.read_text(encoding="utf-8")

    s = replace_once(
        s,
        '    audio_dex = build_extension("audio", stubs)',
        '    audio_dex = build_extension("audio", stubs)\n'
        '    power_dex = build_extension("power", stubs)\n'
        '    rnnoise_dex = build_extension("rnnoise", stubs)',
        "build.py build_extension power/rnnoise",
    )
    s = replace_once(
        s,
        '        add("extensions/audio.mpe", read_single_dex(audio_dex, "extensions/audio.mpe"))',
        '        add("extensions/audio.mpe", read_single_dex(audio_dex, "extensions/audio.mpe"))\n'
        '        add("extensions/power.mpe", read_single_dex(power_dex, "extensions/power.mpe"))\n'
        '        add("extensions/rnnoise.mpe", read_single_dex(rnnoise_dex, "extensions/rnnoise.mpe"))',
        "build.py pack power/rnnoise mpe",
    )

    s = replace_once(
        s,
        '    generate_patches_markdown()',
        '    generate_patches_markdown()\n    sync_readme_counts()',
        "build.py call sync_readme_counts",
    )
    # Guard against accidentally omitting any of our 4 custom features from runtime injection / patches-list.json.
    s = replace_once(
        s,
        '    check_branding()',
        '    check_branding()\n    check_custom_overlay_features()',
        "build.py call check_custom_overlay_features",
    )
    guard_fn = '''
def sync_readme_counts():
    """Keep README.md patch and safe-tier counts in sync with the generated patches-list.json."""
    import re
    readme_file = ROOT / "README.md"
    plist_file = ROOT / "patches-list.json"
    if not readme_file.is_file() or not plist_file.is_file():
        return
    patches = json.loads(plist_file.read_text(encoding="utf-8")).get("patches", [])
    total = len(patches)
    safe = sum(1 for p in patches if not str(p.get("description", "") or "").startswith(("Account risk:", "Client-only:")))
    text = readme_file.read_text(encoding="utf-8")
    text = re.sub(r"\\*\\*\\d+ offline-first patches", f"**{total} offline-first patches", text)
    text = re.sub(r"Morphe%20Patches-\\d+-", f"Morphe%20Patches-{total}-", text)
    text = re.sub(r"Browse All \\d+ Patches", f"Browse All {total} Patches", text)
    text = re.sub(r"All remaining \\d+ patches", f"All remaining {safe} patches", text)
    text = re.sub(r"with Morphe CLI \\(all \\d+ patches\\)", f"with Morphe CLI (all {total} patches)", text)
    text = re.sub(r"table of all \\d+ patches", f"table of all {total} patches", text)
    readme_file.write_text(text, encoding="utf-8")


def check_custom_overlay_features():
    """Fail if any custom overlay patch or runtime feature key was dropped."""
    plist = json.loads((ROOT / "patches-list.json").read_text(encoding="utf-8"))
    names = {p.get("name") for p in plist.get("patches", [])}
    required_names = {
        "Keep Bluetooth audio clear in calls",
        "Keep calls alive & low power",
        "RNNoise noise suppression",
        "Online duration",
    }
    missing = sorted(required_names - names)
    if missing:
        raise SystemExit(f"Custom overlay patches missing from patches-list.json: {missing}")
    print("Custom overlay patches: verified all 4 present", flush=True)
'''
    s = replace_once(s, 'def check_branding():', guard_fn + '\ndef check_branding():', "build.py def check_custom_overlay_features")

    # Point release manifest and patches-bundle.json URLs to our public overlay repo.
    s = replace_once(
        s,
        '"Source: https://github.com/Kevz-ozz/Bettercord-Patches",',
        f'"Source: https://github.com/{repo_slug}",',
        "build.py MANIFEST Source",
    )
    s = replace_once(
        s,
        '"Website: https://github.com/Kevz-ozz/Bettercord-Patches",',
        f'"Website: https://github.com/{repo_slug}",',
        "build.py MANIFEST Website",
    )
    s = replace_once(
        s,
        '    if not metadata["download_url"].startswith("https://github.com/Kevz-ozz/Bettercord-Patches/releases/download/"):',
        f'    if not metadata["download_url"].startswith("https://github.com/{repo_slug}/releases/download/"):',
        "build.py check_metadata download_url",
    )
    s = replace_once(
        s,
        '"download_url": f"https://github.com/Kevz-ozz/Bettercord-Patches/releases/download/{RELEASE_TAG}/{ASSET_NAME}",',
        f'"download_url": f"https://github.com/{repo_slug}/releases/download/{{RELEASE_TAG}}/{{ASSET_NAME}}",',
        "build.py release_metadata download_url",
    )
    s = replace_once(
        s,
        '"page_url": f"https://github.com/Kevz-ozz/Bettercord-Patches/releases/tag/{RELEASE_TAG}",',
        f'"page_url": f"https://github.com/{repo_slug}/releases/tag/{{RELEASE_TAG}}",',
        "build.py release_metadata page_url",
    )

    # Omit public_key when unsigned (matches Venus-Patches): Morphe Manager treats "public_key": "" as a key mismatch.
    s = replace_once(
        s,
        '''    metadata = {
        "created_at": created_at,
        "description": release_summary(),
        "download_url": f"https://github.com/{repo_slug}/releases/download/{RELEASE_TAG}/{ASSET_NAME}",
        "page_url": f"https://github.com/{repo_slug}/releases/tag/{RELEASE_TAG}",
        "public_key": pub_key,
        "signature_download_url": "",
        "version": VERSION,
    }'''.replace("{repo_slug}", repo_slug),
        '''    metadata = {
        "created_at": created_at,
        "description": release_summary(),
        "download_url": f"https://github.com/{repo_slug}/releases/download/{RELEASE_TAG}/{ASSET_NAME}",
        "page_url": f"https://github.com/{repo_slug}/releases/tag/{RELEASE_TAG}",
        "signature_download_url": "",
        "version": VERSION,
    }
    if pub_key:
        metadata["public_key"] = pub_key'''.replace("{repo_slug}", repo_slug),
        "build.py omit empty public_key",
    )

    # Allow unsigned local/overlay builds unless BETTERCORD_REQUIRE_SIGNATURE=1; remove upstream morphe-signing.pub mismatch.
    pub_file = bc / "morphe-signing.pub"
    if pub_file.is_file():
        pub_file.unlink()
    bp.write_text(s, encoding="utf-8")


def patch_versions_and_docs(bc: Path, repo_slug: str, discord_version: str) -> str:
    gp_path = bc / "gradle.properties"
    gp = gp_path.read_text(encoding="utf-8")
    m_ver = re.search(r"^version\s*=\s*(\S+)", gp, re.M)
    if not m_ver:
        raise SystemExit("[overlay] gradle.properties missing version=")
    upstream_ver = m_ver.group(1)
    rev = (OVERLAY_ROOT / "version.txt").read_text(encoding="utf-8").strip()
    new_ver = f"{upstream_ver}-ext.{rev}"

    gp = re.sub(r"^version\s*=\s*\S+", f"version = {new_ver}", gp, flags=re.M)
    gp = re.sub(r"^releaseTag\s*=\s*\S+", f"releaseTag = v{new_ver}", gp, flags=re.M)
    gp = re.sub(r"^releaseAsset\s*=\s*\S+", f"releaseAsset = patches-{new_ver}.mpp", gp, flags=re.M)
    gp_path.write_text(gp, encoding="utf-8")

    # Update runtime revision in 00_core.js (bc_tool.stitch copies it into bootstrap.js).
    core_path = bc / "patches/src/main/js/00_core.js"
    core = core_path.read_text(encoding="utf-8")
    core = replace_once(
        core,
        f'const revision = "{upstream_ver}";',
        f'const revision = "{new_ver}";',
        "00_core revision",
    )
    core_path.write_text(core, encoding="utf-8")

    # Prepend Morphe-compatible CHANGELOG entry
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    cl_path = bc / "CHANGELOG.md"
    cl = cl_path.read_text(encoding="utf-8")
    entry = (
        f"## {new_ver} ({today})\n\n"
        "### 🚀 Updated App Support\n\n"
        f"* **Discord - {discord_version} with Custom Overlay:** Built cleanly on upstream Bettercord `v{upstream_ver}` for Discord `{discord_version}`\n\n"
        "### ✨ New Features\n\n"
        "* **Discord - RNNoise Neural Noise Suppression:** Added offline 4-ABI RNNoise mic suppression replacing the Krisp noise suppression picker with RNNoise, Standard, and None\n"
        "* **Discord - Keep Calls Alive & Low Power:** Added renewed partial wake lock, toggleable Wi-Fi lock, mid-sleep video pause, recent exit diagnostics, Motorola BatteryCare warning, and 3-minute idle disconnect guard\n"
        "* **Discord - Online Duration:** Added local presence tracking for friends across Online, Idle, Do Not Disturb, and Offline / Invisible with profile card and live status list\n\n"
        "### 🐛 Bug Fixes\n\n"
        "* **Discord - Stuck Call Notification Cleanup:** Fixed stale voice notification handler (9000), screenshare boot handler, and orphaned ongoing call notifications (8761) remaining after leaving a call or switching it to PC\n\n"
        "### 🔧 Improvements\n\n"
        "* **Discord - Bluetooth Output Status & Mic Selector:** Upgraded Keep Bluetooth audio clear in calls with accurate Bluetooth output icon/checkmark reporting and Change Audio Input mic picker\n\n"
        "### ⚡ Performance Improvements\n\n"
        "* **Discord - Background Logging Throttling:** Throttled noisy RTC stats actions independently and slowed background debug log flushes to 60 seconds\n\n"
    )
    cl_path.write_text(entry + cl, encoding="utf-8")

    # Pre-update README.md version & expected patch count (+3 new patches: callSleep, rnnoise, onlineTime)
    readme_path = bc / "README.md"
    if readme_path.is_file():
        readme = readme_path.read_text(encoding="utf-8")
        plist = json.loads((bc / "patches-list.json").read_text(encoding="utf-8"))
        old_total = len(plist.get("patches", []))
        old_safe = sum(1 for p in plist.get("patches", []) if not str(p.get("description", "") or "").startswith(("Account risk:", "Client-only:")))
        new_total = old_total + 3
        new_safe = old_safe + 3
        readme = readme.replace(f"v{upstream_ver}", f"v{new_ver}")
        readme = readme.replace(f"**{old_total} offline-first patches", f"**{new_total} offline-first patches")
        readme = readme.replace(f"Morphe%20Patches-{old_total}-", f"Morphe%20Patches-{new_total}-")
        readme = readme.replace(f"Browse All {old_total} Patches", f"Browse All {new_total} Patches")
        readme = readme.replace(f"All remaining {old_safe} patches", f"All remaining {new_safe} patches")
        readme = readme.replace(f"with Morphe CLI (all {old_total} patches)", f"with Morphe CLI (all {new_total} patches)")
        readme = readme.replace(f"table of all {old_total} patches", f"table of all {new_total} patches")
        readme_path.write_text(readme, encoding="utf-8")

    return new_ver


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply custom Bettercord overlay onto a clean upstream tag")
    parser.add_argument("target", help="Path to clean Bettercord-Patches checkout")
    parser.add_argument("--repo", default=os.environ.get("OVERLAY_REPO", "imhiccup7/Bettercord-Extended"),
                        help="GitHub owner/repo slug for release URLs")
    args = parser.parse_args()

    bc = Path(args.target).resolve()
    if not (bc / "patches/src/main/js/00_core.js").is_file():
        raise SystemExit(f"[overlay] {bc} does not look like a Bettercord-Patches checkout")

    core_js = (bc / "patches/src/main/js/00_core.js").read_text(encoding="utf-8")
    m_dv = re.search(r'const DISCORD_VERSION\s*=\s*"([^"]+)"', core_js)
    if not m_dv:
        raise SystemExit("[overlay] Could not read DISCORD_VERSION from 00_core.js")
    discord_version = m_dv.group(1)

    check_upstream_slots(bc)
    mods = resolve_modules(bc, discord_version)
    copy_extensions_and_libs(bc)
    patch_i18n(bc)
    patch_kotlin(bc)
    patch_js(bc, mods)
    patch_build_py(bc, args.repo)
    new_ver = patch_versions_and_docs(bc, args.repo, discord_version)

    print(f"[overlay] Applied cleanly: version={new_ver} discord={discord_version} repo={args.repo}")
    print(f"[overlay] Resolved {len(mods)} Metro module IDs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
