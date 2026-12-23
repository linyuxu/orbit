package dev.orbit.app

import android.content.Context
import android.content.SharedPreferences
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Base64
import org.json.JSONObject
import org.webrtc.DataChannel
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.audio.JavaAudioDeviceModule
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.nio.ByteBuffer
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.min
import kotlin.math.sin

/**
 * The voice call's media, the app's own (ios/Orbit/NativeCall.swift's port): native WebRTC (the microphone, the voice,
 * the data channel "oai-events"), held by CallService (a foreground service of type microphone, with its
 * notification: End, Mute, Speaker), so it goes on with the screen off or another app in front, which the page's own
 * WebRTC in Chrome does not promise. The page does the call's steps (web/src/voice-core.js: the offer goes to POST
 * /api/live/start, the answer comes back); this does the media and tells the page what happens
 * ({t: state | dc | muted | route | ended | log}). Ended from the notification or by the far side, it tells the server
 * itself (POST /api/live/stop with the call), for the page may be asleep then.
 */
object NativeCall {
    private lateinit var app: Context
    private lateinit var prefs: SharedPreferences
    private lateinit var factory: PeerConnectionFactory
    private lateinit var audio: AudioManager
    private val main = Handler(Looper.getMainLooper())

    /** The page (MainActivity sets it); logs from before it ran wait in `pending`. */
    var emit: (JSONObject) -> Unit = {}
    var onEnded: () -> Unit = {}  // (an app update that waited for the hang-up)
    private val pending = ArrayList<JSONObject>()
    var pageReady = false
        set(v) { field = v; if (v) { val p = ArrayList(pending); pending.clear(); p.forEach { emit(it) } } }

    private var pc: PeerConnection? = null
    private var dc: DataChannel? = null
    private var track: org.webrtc.AudioTrack? = null
    private var base = ""; private var token = ""; private var callId = ""
    var name = "Orbit"; private set
    var phase = "Connecting…"; private set
    var muted = false; private set
    var speaker = true; private set
    var startedAt = 0L; private set
    private var offerDone: ((Result<String>) -> Unit)? = null
    private var ending = false
    private var audioUp = false
    private var chimedStart = false
    private var offers = 0
    private var audioGen = 0
    private var focus: AudioFocusRequest? = null
    private var player: MediaPlayer? = null
    private lateinit var adm: JavaAudioDeviceModule
    private var loud = false  // (the media path: wantsLoud; fixed for a call, read again at the next)
    private var sco = false  // (Android 11: the Bluetooth link this call opened)

    val live get() = pc != null || audioUp

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        prefs = app.getSharedPreferences("orbit", Context.MODE_PRIVATE)
        audio = app.getSystemService(AudioManager::class.java)
        PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(app).createInitializationOptions())
        loud = wantsLoud()
        makeFactory()
    }

    /** Which way a call's sound goes. A phone's or a tablet's: the voice path (its own volume, the device's echo
     *  canceller). An Echo's: the media path, as music: its voice path is faint at full volume, and it is a loudspeaker
     *  and nothing else; the echo is then taken out by WebRTC. `adb shell am start -n dev.orbit.app/.MainActivity --es
     *  audio loud` (or voice, auto) sets it for a device, from the next call on. */
    private fun wantsLoud() = when (prefs.getString("audio", "auto")) {
        "loud" -> true
        "voice" -> false
        else -> Build.MODEL.startsWith("Echo")
    }

    fun setAudioPath(v: String) {
        if (v !in setOf("loud", "voice", "auto")) return
        prefs.edit().putString("audio", v).apply()
        log("audio path", mapOf("set" to v))
    }

    private fun attrs(content: Int) = AudioAttributes.Builder()
        .setUsage(if (loud) AudioAttributes.USAGE_MEDIA else AudioAttributes.USAGE_VOICE_COMMUNICATION)
        .setContentType(content).build()

    private fun makeFactory() {
        adm = JavaAudioDeviceModule.builder(app)
            .setUseHardwareAcousticEchoCanceler(!loud)  // (off: WebRTC's own takes over)
            .setUseHardwareNoiseSuppressor(!loud)
            .setAudioSource(if (loud) MediaRecorder.AudioSource.VOICE_RECOGNITION else MediaRecorder.AudioSource.VOICE_COMMUNICATION)
            .setAudioAttributes(attrs(AudioAttributes.CONTENT_TYPE_SPEECH))
            .createAudioDeviceModule()
        factory = PeerConnectionFactory.builder().setAudioDeviceModule(adm).createPeerConnectionFactory()
    }

    /** The path changed since the last call: WebRTC's audio is made anew (no peer open). */
    private fun freshPath() {
        if (audioUp || wantsLoud() == loud) return
        loud = !loud
        factory.dispose(); adm.release()
        makeFactory()
    }

    fun log(what: String, more: Map<String, Any?> = emptyMap()) {
        val ev = JSONObject().put("t", "log").put("what", what).put("at", System.currentTimeMillis() / 1000.0)
        more.forEach { (k, v) -> ev.put(k, v) }
        if (pageReady) emit(ev) else { pending.add(ev); if (pending.size > 50) pending.removeAt(0) }
    }

    // ------------------------------------------------------------------ the page's steps
    /** A new peer connection and its offer (ICE gathered: the server takes one SDP). The first one starts the service. */
    fun offer(base: String, token: String, name: String, sid: String, speaker: Boolean, done: (Result<String>) -> Unit) {
        this.base = base; this.token = token; this.name = name; this.speaker = speaker; ending = false
        offers++
        prefs.edit().apply {
            if (base.isNotEmpty()) { putString("base", base); putString("token", token) }
            if (sid.isNotEmpty()) { putString("lastSid", sid); putString("lastName", name) }
            putBoolean("speaker", speaker)
        }.apply()
        closePeer()
        freshPath()
        if (!CallService.on) { startedAt = System.currentTimeMillis(); CallService.start(app) }
        audioOn()
        val cfg = PeerConnection.RTCConfiguration(emptyList()).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            continualGatheringPolicy = PeerConnection.ContinualGatheringPolicy.GATHER_ONCE
        }
        val p = factory.createPeerConnection(cfg, Observer()) ?: run { done(Result.failure(Exception("no peer connection"))); return }
        pc = p
        val t = factory.createAudioTrack("mic", factory.createAudioSource(MediaConstraints()))
        t.setEnabled(!muted)
        track = t
        p.addTrack(t, listOf("mic"))
        dc = p.createDataChannel("oai-events", DataChannel.Init()).also { it.registerObserver(Channel(it)) }
        offerDone = done
        p.createOffer(object : Sdp() {
            override fun onCreateSuccess(sdp: SessionDescription) {
                // (each step on the main thread and only while p is the call's: hung up meanwhile, it is disposed, and
                // touching it then takes the whole app down)
                main.post {
                    if (pc !== p) return@post
                    p.setLocalDescription(object : Sdp() {
                        override fun onSetSuccess() {
                            main.post { if (pc === p && p.iceGatheringState() == PeerConnection.IceGatheringState.COMPLETE) finishOffer(p) }
                            main.postDelayed({ finishOffer(p) }, 3000)  // (whatever it has by then)
                        }
                        override fun onSetFailure(e: String?) = failOffer(e ?: "setLocalDescription")
                    }, sdp)
                }
            }
            override fun onCreateFailure(e: String?) = failOffer(e ?: "createOffer")
        }, MediaConstraints())
    }

    private fun finishOffer(p: PeerConnection) {
        main.post {
            if (pc !== p) return@post
            val f = offerDone ?: return@post
            val sdp = p.localDescription?.description ?: return@post
            offerDone = null
            f(Result.success(sdp))
        }
    }

    private fun failOffer(e: String) { main.post { offerDone?.let { offerDone = null; it(Result.failure(Exception(e))) } } }

    fun answer(sdp: String, call: String, done: (String?) -> Unit) {
        callId = call
        val p = pc ?: run { done("no call"); return }
        p.setRemoteDescription(object : Sdp() {
            override fun onSetSuccess() { main.post { done(null) } }
            override fun onSetFailure(e: String?) { main.post { done(e ?: "setRemoteDescription") } }
        }, SessionDescription(SessionDescription.Type.ANSWER, sdp))
    }

    fun mute(on: Boolean) {
        muted = on
        track?.setEnabled(!on)
        CallService.update(app)
    }

    /** From the notification: the page hears it (its mute button follows). */
    fun muteHere(on: Boolean) { mute(on); emit(JSONObject().put("t", "muted").put("on", on)) }

    fun setPhase(p: String) { if (p.isNotEmpty() && p != phase) { phase = p; CallService.update(app) } }

    /** The peer connection only (a transfer: the service and the audio go on into the next offer). */
    fun closePeer() {
        dc?.unregisterObserver(); dc?.close(); dc?.dispose()
        pc?.close(); pc?.dispose()
        dc = null; pc = null; track = null; offerDone = null
    }

    /** The page hung up (it has told the server). */
    fun end() {
        if (ending) return
        ending = true
        closePeer()
        finished()
    }

    /** Ended here (the notification's End) or over there (the far side closed): the server, then the page. */
    fun endedOutside(tellServer: Boolean, why: String) {
        if (ending) return
        ending = true
        log("ended here", mapOf("why" to why))
        emit(JSONObject().put("t", "ended"))
        // the server first (it ends the call as asked: "close_requested"), then the media: closed first, the server
        // saw the connection drop before the request came ("connection_lost", in the call's note)
        val was = offers  // (not the peer: the page, told "ended", closes it meanwhile)
        var once = false
        val done = Runnable {
            if (once) return@Runnable
            once = true
            if (offers == was) { closePeer(); finished() }  // (a new call meanwhile: its own)
        }
        if (tellServer && stopOnServer { main.post(done) }) main.postDelayed(done, 2000) else done.run()
    }

    private fun finished() {
        val chimed = chimedStart
        callId = ""; muted = false; phase = "Connecting…"; chimedStart = false
        CallService.stop(app)
        // the end sound to its last note, then the audio goes (unless a new call has it by then): let go while it
        // sounded (after 0.9 s of its 1.6), the rest of it came out by the media path, a burst
        val gen = audioGen
        var once = false
        val over = {
            if (!once) {
                once = true
                if (audioGen == gen && pc == null) audioOff()
                main.postDelayed({ if (!live) onEnded() }, 600)
            }
        }
        if (chimed && audioUp && chime(false, over)) main.postDelayed(over, 2500) else over()
    }

    /** POST /api/live/stop with the call; `then` when it answered (or failed). False: nothing to tell. */
    private fun stopOnServer(then: () -> Unit): Boolean {
        val id = callId; val b = base; val tok = token
        if (id.isEmpty() || b.isEmpty()) return false
        Thread {
            try {
                val c = URL("$b/api/live/stop").openConnection() as HttpURLConnection
                c.requestMethod = "POST"; c.doOutput = true; c.connectTimeout = 8000; c.readTimeout = 8000
                c.setRequestProperty("Content-Type", "application/json")
                if (tok.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $tok")
                c.outputStream.use { it.write(JSONObject().put("call", id).toString().toByteArray()) }
                c.responseCode; c.disconnect()
            } catch (_: Exception) {}
            then()
        }.start()
        return true
    }

    // ------------------------------------------------------------------ audio: the route, the focus
    private fun audioOn() {
        if (audioUp) return
        focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT).setAudioAttributes(attrs(AudioAttributes.CONTENT_TYPE_SPEECH))
            .setOnAudioFocusChangeListener { log("audio focus", mapOf("change" to it)) }.build()
        audio.requestAudioFocus(focus!!)
        if (!loud) audio.mode = AudioManager.MODE_IN_COMMUNICATION
        audioUp = true
        audioGen++
        applyRoute()
        val stream = if (loud) AudioManager.STREAM_MUSIC else AudioManager.STREAM_VOICE_CALL
        log("audio on", mapOf("earpiece" to hasEarpiece(), "path" to if (loud) "media" else "voice",
            "volume" to "${audio.getStreamVolume(stream)}/${audio.getStreamMaxVolume(stream)}",
            "deviceAec" to JavaAudioDeviceModule.isBuiltInAcousticEchoCancelerSupported(), "device" to Build.MODEL))
    }

    private fun audioOff() {
        if (!audioUp) return
        audioUp = false
        if (!loud) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) audio.clearCommunicationDevice() else clearRouteBefore12()
            audio.mode = AudioManager.MODE_NORMAL
        }
        focus?.let { audio.abandonAudioFocusRequest(it) }
        focus = null
    }

    /** Where a call can be heard: Android 12's communication devices; before it, every output there is. */
    private fun outputs(): List<AudioDeviceInfo> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) audio.availableCommunicationDevices
        else audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS).toList()

    fun hasEarpiece() = outputs().any { it.type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE }

    /** The speaker or the receiver (a tablet has none: the speaker); headphones and Bluetooth stay as they are. */
    private fun applyRoute() {
        if (loud) { sayRoute(AudioDeviceInfo.TYPE_BUILTIN_SPEAKER); return }  // (media: Android's own routing)
        val devs = outputs()
        val external = devs.firstOrNull {
            it.type in setOf(AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLE_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADSET,
                AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_USB_HEADSET)
        }
        val want = external ?: devs.firstOrNull {
            it.type == if (speaker || !hasEarpiece()) AudioDeviceInfo.TYPE_BUILTIN_SPEAKER else AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (want != null) audio.setCommunicationDevice(want)
            sayRoute(audio.communicationDevice?.type)
        } else {
            routeBefore12(want?.type)
            sayRoute(want?.type)
        }
    }

    /** Android 11 has no communication device to set: the speaker is a switch, Bluetooth a link opened and closed; with
     *  both off, sound goes to the headphones when they are in, else to the receiver. */
    @Suppress("DEPRECATION")
    private fun routeBefore12(type: Int?) {
        val bt = type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO
        if (bt && !sco) { audio.startBluetoothSco(); audio.isBluetoothScoOn = true; sco = true }
        else if (!bt) closeSco()
        audio.isSpeakerphoneOn = type == null || type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
    }

    @Suppress("DEPRECATION")
    private fun clearRouteBefore12() { closeSco(); audio.isSpeakerphoneOn = false }

    @Suppress("DEPRECATION")
    private fun closeSco() { if (sco) { audio.isBluetoothScoOn = false; audio.stopBluetoothSco(); sco = false } }

    private fun sayRoute(type: Int?) {
        val out = when (type) {
            AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> "Speaker"
            AudioDeviceInfo.TYPE_BUILTIN_EARPIECE -> "Receiver"
            AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLE_HEADSET -> "Bluetooth"
            AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_USB_HEADSET -> "Headphones"
            else -> ""
        }
        emit(JSONObject().put("t", "route").put("out", out).put("speaker", speaker))
    }

    fun setSpeaker(on: Boolean) {
        speaker = on
        if (audioUp) applyRoute()
        CallService.update(app)
        log("speaker", mapOf("on" to on))
    }

    // ------------------------------------------------------------------ the call's sounds (heard with the screen off)
    /** The page's sounds (Settings → Voice → Sound, WAV in base64, sent with each offer); off: none. */
    fun setChimes(start: String?, end: String?, off: Boolean) {
        prefs.edit().putBoolean("chimeOff", off).apply()
        if (start != null && end != null) {
            File(app.filesDir, "chime-start.wav").writeBytes(Base64.decode(start, Base64.DEFAULT))
            File(app.filesDir, "chime-end.wav").writeBytes(Base64.decode(end, Base64.DEFAULT))
        }
    }

    /** `over` when it has sounded (or failed to). False: no sound, `over` never comes. */
    private fun chime(start: Boolean, over: () -> Unit = {}): Boolean {
        if (prefs.getBoolean("chimeOff", false)) return false
        val f = File(app.filesDir, if (start) "chime-start.wav" else "chime-end.wav")
        if (!f.exists()) f.writeBytes(tones(if (start) doubleArrayOf(392.0, 493.88, 587.33) else doubleArrayOf(587.33, 493.88, 392.0)))
        try {
            player?.release()
            player = MediaPlayer().apply {
                setAudioAttributes(attrs(AudioAttributes.CONTENT_TYPE_SONIFICATION))
                if (loud) setVolume(0.4f, 0.4f)  // (made for the voice path's faint volume)
                setOnCompletionListener { main.postDelayed({ over() }, 150) }  // (the last of it still in the speaker's buffer)
                setOnErrorListener { _, _, _ -> over(); true }
                setDataSource(f.absolutePath); prepare(); start()
            }
            log(if (start) "start sound" else "end sound")
            return true
        } catch (e: Exception) { log("sound failed", mapOf("error" to e.message)); return false }
    }

    /** Orbit's three notes (as the iPhone app makes them), when the page has sent none yet. */
    private fun tones(notes: DoubleArray, note: Double = 0.45, level: Double = 0.5): ByteArray {
        val rate = 24000
        val pcm = ArrayList<Short>()
        for (f in notes) for (i in 0 until (note * rate).toInt()) {
            val t = i.toDouble() / rate
            val env = min(1.0, t / 0.015) * exp(-3.2 * t / note)
            val v = (sin(2 * PI * f * t) + 0.2 * sin(4 * PI * f * t)) / 1.2 * env * level
            pcm.add((v.coerceIn(-1.0, 1.0) * 32767).toInt().toShort())
        }
        val bytes = pcm.size * 2
        val b = ByteBuffer.allocate(44 + bytes).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        b.put("RIFF".toByteArray()).putInt(36 + bytes).put("WAVEfmt ".toByteArray()).putInt(16).putShort(1).putShort(1)
            .putInt(rate).putInt(rate * 2).putShort(2).putShort(16).put("data".toByteArray()).putInt(bytes)
        pcm.forEach { b.putShort(it) }
        return b.array()
    }

    // ------------------------------------------------------------------ WebRTC
    private open class Sdp : SdpObserver {
        override fun onCreateSuccess(sdp: SessionDescription) {}
        override fun onSetSuccess() {}
        override fun onCreateFailure(e: String?) {}
        override fun onSetFailure(e: String?) {}
    }

    private class Observer : PeerConnection.Observer {
        override fun onConnectionChange(s: PeerConnection.PeerConnectionState) {
            main.post {
                val p = pc ?: return@post
                if (p.connectionState() != s) return@post
                val name = s.name.lowercase()
                emit(JSONObject().put("t", "state").put("state", name))
                if (s == PeerConnection.PeerConnectionState.CONNECTED && !chimedStart) { chimedStart = true; chime(true) }
                if (s == PeerConnection.PeerConnectionState.FAILED) endedOutside(true, "connection failed")
            }
        }
        override fun onIceGatheringChange(s: PeerConnection.IceGatheringState) {
            if (s == PeerConnection.IceGatheringState.COMPLETE) pc?.let { finishOffer(it) }
        }
        override fun onSignalingChange(s: PeerConnection.SignalingState) {}
        override fun onIceConnectionChange(s: PeerConnection.IceConnectionState) {}
        override fun onIceConnectionReceivingChange(b: Boolean) {}
        override fun onIceCandidate(c: IceCandidate) {}
        override fun onIceCandidatesRemoved(c: Array<out IceCandidate>) {}
        override fun onAddStream(s: MediaStream) {}  // (the voice plays by itself)
        override fun onRemoveStream(s: MediaStream) {}
        override fun onDataChannel(d: DataChannel) {}
        override fun onRenegotiationNeeded() {}
        override fun onAddTrack(r: RtpReceiver, s: Array<out MediaStream>) {}
    }

    private class Channel(val ch: DataChannel) : DataChannel.Observer {
        override fun onBufferedAmountChange(n: Long) {}
        override fun onStateChange() {
            // the far side closed the call (a goodbye, the time ran out): the server knows; the page hears it
            if (ch.state() == DataChannel.State.CLOSED) main.post { if (ch === dc) endedOutside(false, "the far side closed") }
        }
        override fun onMessage(b: DataChannel.Buffer) {
            if (b.binary) return
            val bytes = ByteArray(b.data.remaining()).also { b.data.get(it) }
            val s = String(bytes, Charsets.UTF_8)
            main.post { if (ch === dc) emit(JSONObject().put("t", "dc").put("data", s)) }
        }
    }
}
