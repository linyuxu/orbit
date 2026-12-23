package dev.orbit.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONObject

/**
 * Orbit's page in a WebView: the link Settings → Machines → Tablet… (or Phone…) shows, scanned or pasted once. The page
 * is the app: everything but the voice call's audio, which NativeCall does. The page finds it as the iPhone app's
 * (window.OrbitNative.call and window.webkit.messageHandlers.orbit, web/src/voice-core.js): the same bridge, here a
 * document-start script that hands its messages to OrbitAndroid.postMessage.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private val prefs by lazy { getSharedPreferences("orbit", MODE_PRIVATE) }
    private var fileCb: ValueCallback<Array<Uri>>? = null
    private var micWaits = ArrayList<(Boolean) -> Unit>()

    private val shim = """
        window.OrbitNative = {call: true, version: 1, app: 'android'};
        window.webkit = window.webkit || {};
        window.webkit.messageHandlers = window.webkit.messageHandlers || {};
        window.webkit.messageHandlers.orbit = {postMessage: function (m) { OrbitAndroid.postMessage(JSON.stringify(m)); }};
    """.trimIndent()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        NativeCall.init(this)
        val root = FrameLayout(this)
        web = WebView(this)
        root.addView(web)
        setContentView(root)
        window.setBackgroundDrawable(android.graphics.drawable.ColorDrawable(Color.parseColor("#F9F9F8")))
        // full screen: the status bar, the navigation bar and Samsung's taskbar hidden (a swipe in from the edge shows
        // them for a moment); what still takes room (the keyboard, a cutout, a bar swiped in) is padding, so the page
        // is never under it
        root.setOnApplyWindowInsetsListener { v, ins ->
            val b = ins.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsets.CONSUMED
        }
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            setSupportMultipleWindows(true)
            javaScriptCanOpenWindowsAutomatically = true
            userAgentString = "$userAgentString OrbitAndroid/${Updater.installed(this@MainActivity)}"  // (the build, in the server's logs)
        }
        CookieManager.getInstance().setAcceptCookie(true)
        WebView.setWebContentsDebuggingEnabled(true)  // (chrome://inspect on the Mac, over USB)
        web.addJavascriptInterface(Bridge(), "OrbitAndroid")
        if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            WebViewCompat.addDocumentStartJavaScript(web, shim, setOf("*"))
        }
        web.webViewClient = Client()
        web.webChromeClient = Chrome()
        NativeCall.emit = { ev -> runOnUiThread { web.evaluateJavascript("window.__orbitNative && window.__orbitNative($ev)", null) } }
        NativeCall.onEnded = { Updater.afterCall(this, server(), linkToken()) }
        fullScreen()
        NativeCall.log("app open", mapOf("build" to Updater.installed(this)))  // (which build a device runs: the server's page.log)
        askPermissions()
        intent?.getStringExtra("audio")?.let { NativeCall.setAudioPath(it) }
        val given = intent?.takeIf { it.action == ACTION_LINK }?.getStringExtra("link")
        val link = prefs.getString("link", null)
        when {
            given != null && given.startsWith("http") -> pair(given)  // (android/install.sh --link: paired as installed)
            link != null && intent?.action != ACTION_LINK -> web.loadUrl(link)
            else -> askLink()
        }
    }

    /** Back in front: a newer build of the app? (at most once a minute; the server's word: at once, op "update") */
    override fun onResume() {
        super.onResume()
        Updater.front = this
        Updater.backFromSettings(this, server(), linkToken())
        Updater.look(this, server(), linkToken())
    }

    /** The server of the link (scheme://host:port), where the app's own requests go. */
    private fun server(): String {
        val u = Uri.parse(prefs.getString("link", "") ?: "")
        return if (u.scheme == null || u.host == null) "" else "${u.scheme}://${u.host}" + (if (u.port > 0) ":${u.port}" else "")
    }

    private fun fullScreen() {
        window.insetsController?.apply {
            hide(WindowInsets.Type.systemBars())
            systemBarsBehavior = android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    /** Back in front, or a dialog or the keyboard gone: the bars hide again. */
    override fun onWindowFocusChanged(has: Boolean) {
        super.onWindowFocusChanged(has)
        if (has) fullScreen()
    }

    override fun onNewIntent(i: Intent) {
        super.onNewIntent(i)
        i.getStringExtra("audio")?.let { NativeCall.setAudioPath(it) }
        if (i.action != ACTION_LINK) return
        val given = i.getStringExtra("link")
        if (given != null && given.startsWith("http")) pair(given) else askLink()
    }

    /** Back: the page's history, else Orbit goes behind (not closed: a call goes on). */
    @Deprecated("Deprecated in Java")
    override fun onBackPressed() { if (web.canGoBack()) web.goBack() else moveTaskToBack(true) }

    private fun askPermissions() {
        val want = listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS, Manifest.permission.BLUETOOTH_CONNECT)
            .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (want.isNotEmpty()) requestPermissions(want.toTypedArray(), REQ_PERMS)
    }

    private fun withMic(then: (Boolean) -> Unit) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { then(true); return }
        micWaits.add(then)
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, res: IntArray) {
        val mic = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        val w = ArrayList(micWaits); micWaits.clear(); w.forEach { it(mic) }
    }

    // ------------------------------------------------------------------ pairing
    private fun pair(link: String) {
        prefs.edit().putString("link", link).apply()
        web.loadUrl(link)
    }

    /** The link: scanned from Settings → Machines → Tablet… (or Phone…), or pasted (the shortcut "Change link" later). */
    private fun askLink() {
        val input = EditText(this).apply {
            hint = "https://…:8443/?token=…"
            setSingleLine()
            val clip = getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.text?.toString()
            setText(prefs.getString("link", null) ?: clip?.takeIf { it.contains("token=") } ?: "")
        }
        AlertDialog.Builder(this)
            .setTitle("Orbit's link")
            .setMessage("On the Mac: Orbit → Settings → Machines → Tablet… (or Phone…). Scan its code, or paste its link.")
            .setView(input)
            .setPositiveButton("Open") { _, _ ->
                val s = input.text.toString().trim()
                if (s.startsWith("http")) pair(s) else askLink()
            }
            .setNeutralButton("Scan the code") { _, _ -> scan() }
            .setNegativeButton("Cancel") { _, _ -> prefs.getString("link", null)?.let { if (web.url == null) web.loadUrl(it) } }
            .setCancelable(prefs.getString("link", null) != null)
            .show()
    }

    private fun scan() {
        GmsBarcodeScanning.getClient(this).startScan()
            .addOnSuccessListener { code ->
                val s = code.rawValue ?: ""
                if (s.startsWith("http") && s.contains("token=")) pair(s) else { toast("Not Orbit's link: $s"); askLink() }
            }
            .addOnFailureListener { toast("Could not scan: ${it.message}"); askLink() }
            .addOnCanceledListener { askLink() }
    }

    private fun toast(s: String) = android.widget.Toast.makeText(this, s, android.widget.Toast.LENGTH_LONG).show()

    /** The server's token for the app's own requests (the hang-up from the notification): the page's, else the link's. */
    private fun linkToken(): String = Uri.parse(prefs.getString("link", "") ?: "").getQueryParameter("token") ?: ""

    // ------------------------------------------------------------------ the page → the app
    inner class Bridge {
        @JavascriptInterface
        fun postMessage(json: String) {
            val m = try { JSONObject(json) } catch (_: Exception) { return }
            runOnUiThread { handle(m) }
        }
    }

    private fun handle(m: JSONObject) {
        val id = if (m.has("id")) m.getInt("id") else null
        when (m.optString("op")) {
            "offer" -> withMic { ok ->
                if (!ok) { reply(id, error = "the microphone is not allowed (Android Settings → Apps → Orbit → Permissions)", name = "NotAllowedError"); return@withMic }
                NativeCall.setChimes(m.optString("chimeStart").ifEmpty { null }, m.optString("chimeEnd").ifEmpty { null }, m.optBoolean("chimeOff"))
                val tok = m.optString("token").ifEmpty { linkToken() }
                NativeCall.offer(m.optString("base"), tok, m.optString("name", "Orbit"), m.optString("sid"), m.optBoolean("speaker", true)) { r ->
                    r.fold({ reply(id, JSONObject().put("sdp", it)) }, { reply(id, error = it.message ?: "no offer") })
                }
            }
            "answer" -> NativeCall.answer(m.optString("sdp"), m.optString("call")) { err -> if (err != null) reply(id, error = err) else reply(id) }
            "mute" -> NativeCall.mute(m.optBoolean("on"))
            "speaker" -> NativeCall.setSpeaker(m.optBoolean("on", true))
            "phase" -> NativeCall.setPhase(m.optString("phase"))
            "ready" -> NativeCall.pageReady = true
            "close" -> NativeCall.closePeer()
            "end" -> NativeCall.end()
            "update" -> Updater.look(this, server(), linkToken(), force = true)
        }
    }

    private fun reply(id: Int?, more: JSONObject = JSONObject(), error: String? = null, name: String = "NativeError") {
        id ?: return
        val ev = JSONObject().put("t", "reply").put("id", id).put("ok", error == null)
        if (error != null) ev.put("error", error).put("name", name)
        more.keys().forEach { ev.put(it, more.get(it)) }
        web.evaluateJavascript("window.__orbitNative && window.__orbitNative($ev)", null)
    }

    // ------------------------------------------------------------------ the page's links, microphone, files
    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
            val u = r.url
            val home = Uri.parse(prefs.getString("link", "") ?: "").host
            return when {
                u.scheme in setOf("http", "https") && u.host != home && r.hasGesture() -> { open(u); true }  // (another site: the browser)
                u.scheme !in setOf("http", "https", "about", "blob", "data") -> { open(u); true }  // (tel:, mailto:, …)
                else -> false
            }
        }

        override fun onPageStarted(v: WebView, url: String?, favicon: android.graphics.Bitmap?) {
            NativeCall.pageReady = false
            if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) v.evaluateJavascript(shim, null)
        }

        override fun onReceivedError(v: WebView, r: WebResourceRequest, e: WebResourceError) {
            if (!r.isForMainFrame) return
            AlertDialog.Builder(this@MainActivity)
                .setTitle("Orbit is not answering")
                .setMessage("${e.description}\n\nIs Tailscale on, on this tablet and on the Mac?")
                .setPositiveButton("Try again") { _, _ -> prefs.getString("link", null)?.let { web.loadUrl(it) } }
                .setNeutralButton("Change link") { _, _ -> askLink() }
                .show()
        }

        override fun onRenderProcessGone(v: WebView, d: android.webkit.RenderProcessGoneDetail): Boolean {
            NativeCall.pageReady = false
            recreate()
            return true
        }
    }

    private fun open(u: Uri) { try { startActivity(Intent(Intent.ACTION_VIEW, u)) } catch (_: Exception) {} }

    private inner class Chrome : WebChromeClient() {
        /** The page's microphone (dictation) and camera: Android asks once, for the app. */
        override fun onPermissionRequest(r: PermissionRequest) {
            runOnUiThread {
                if (r.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) withMic { ok -> if (ok) r.grant(r.resources) else r.deny() }
                else r.grant(r.resources)
            }
        }

        /** target=_blank: the browser. */
        override fun onCreateWindow(v: WebView, dialog: Boolean, gesture: Boolean, msg: android.os.Message): Boolean {
            val probe = WebView(this@MainActivity)
            probe.webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(w: WebView, r: WebResourceRequest): Boolean { open(r.url); probe.destroy(); return true }
            }
            (msg.obj as WebView.WebViewTransport).webView = probe
            msg.sendToTarget()
            return true
        }

        /** An attachment: Android's picker. */
        override fun onShowFileChooser(v: WebView, cb: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
            fileCb?.onReceiveValue(null)
            fileCb = cb
            return try { startActivityForResult(p.createIntent().putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.mode == FileChooserParams.MODE_OPEN_MULTIPLE), REQ_FILE); true }
            catch (_: Exception) { fileCb = null; false }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        if (code != REQ_FILE) return
        val uris = when {
            result != RESULT_OK || data == null -> null
            data.clipData != null -> Array(data.clipData!!.itemCount) { data.clipData!!.getItemAt(it).uri }
            data.data != null -> arrayOf(data.data!!)
            else -> null
        }
        fileCb?.onReceiveValue(uris); fileCb = null
    }

    override fun onPause() { super.onPause(); if (Updater.front === this) Updater.front = null }

    override fun onDestroy() {
        NativeCall.emit = {}
        NativeCall.pageReady = false
        (web.parent as? FrameLayout)?.removeView(web)
        web.destroy()
        super.onDestroy()
    }

    companion object {
        const val ACTION_LINK = "dev.orbit.app.LINK"
        private const val REQ_PERMS = 1
        private const val REQ_MIC = 2
        private const val REQ_FILE = 3
    }
}
