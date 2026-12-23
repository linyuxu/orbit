package dev.orbit.app

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * The app updates itself from the Mac: android/install.sh builds dist/Orbit.apk and tells the server, which tells the
 * pages ({t: "android_build"}); the page here tells the app (op "update"). The app also looks when it comes to the
 * front (at most once a minute). Newer than this build (GET /android/version): the APK is downloaded and installed
 * by PackageInstaller, without a question where Android allows it (an app updating itself, USER_ACTION_NOT_REQUIRED),
 * else with the system's one tap. Never during a call: it waits for the hang-up. The app closes as it is replaced;
 * a notification opens the new one (UpdatedReceiver).
 */
object Updater {
    private val main = Handler(Looper.getMainLooper())
    private var busy = false
    private var lastLook = 0L
    var waiting = false; private set  // (a newer build found during a call: after the hang-up)
    var asked = false; private set    // (sent to Android's "Install unknown apps" for Orbit: back from it, look again at once)
    var front: Activity? = null       // (the app in front: the system installer opens from it)
    private const val BLOCKED = "selfUpdateBlocked"  // (this device refuses an app's own session: a Galaxy, its Auto Blocker)

    fun installed(ctx: Context): Long = ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode

    /** Look for a newer build; `force`: now (the server said so), else at most once a minute (a tiny GET). */
    fun look(act: Activity, base: String, token: String, force: Boolean = false) {
        if (busy || base.isEmpty()) return
        if ("arm64-v8a" !in Build.SUPPORTED_ABIS) return  // (the server's build is arm64: a 32-bit device gets its own by adb)
        val now = System.currentTimeMillis()
        if (!force && now - lastLook < 60_000L) return  // (a push missed while it was away, the screen off: caught when it is back)
        lastLook = now
        busy = true
        Thread {
            try {
                val v = JSONObject(get("$base/android/version", token).decodeToString())
                val code = v.optLong("versionCode")
                if (code <= installed(act)) { busy = false; return@Thread }
                main.post {
                    if (NativeCall.live) { waiting = true; busy = false; NativeCall.log("update waits for the hang-up", mapOf("build" to code)); return@post }
                    // Orbit may not install apps yet: Android 16 refuses a self-update then, with no question
                    // ("Self update is blocked by unknown source package", the tablet 20:03); its switch, once
                    if (!act.packageManager.canRequestPackageInstalls()) { busy = false; askPermission(act, code); return@post }
                    NativeCall.log("updating", mapOf("from" to installed(act), "to" to code))
                    Thread { download(act, base, token, code) }.start()
                }
            } catch (e: Exception) { busy = false }
        }.start()
    }

    private fun askPermission(act: Activity, code: Long) {
        if (act.isFinishing) return
        NativeCall.log("update needs the install permission", mapOf("build" to code))
        android.app.AlertDialog.Builder(act)
            .setTitle("Orbit can update itself")
            .setMessage("A new version is ready. Allow Orbit to install apps (once): Android's switch opens; turn it on and come back.")
            .setPositiveButton("Allow") { _, _ ->
                asked = true
                act.startActivity(Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    android.net.Uri.parse("package:${act.packageName}")))
            }
            .setNegativeButton("Later", null)
            .show()
    }

    /** Back from Android's switch: on, the update goes now. */
    fun backFromSettings(act: Activity, base: String, token: String) {
        if (!asked) return
        asked = false
        if (act.packageManager.canRequestPackageInstalls()) look(act, base, token, force = true)
    }

    /** The installer refused the app's own session as a self-update (a Galaxy: "Self update is blocked by unknown
     *  source package", its Auto Blocker or One UI's rule): the same APK opens in the system installer, one tap
     *  (Update); remembered, so the next build goes there at once. */
    fun blocked(ctx: Context) {
        ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE).edit().putBoolean(BLOCKED, true).apply()
        main.post { handOff(ctx, 0) }
    }

    private fun handOff(ctx: Context, code: Long) {
        val apk = File(ctx.cacheDir, "update.apk")
        if (!apk.exists()) return
        val uri = androidx.core.content.FileProvider.getUriForFile(ctx, "dev.orbit.app.files", apk)
        val open = Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        NativeCall.log("update to the system installer", mapOf("build" to code))
        val act = front
        if (act != null && !act.isFinishing) { try { act.startActivity(open); return } catch (_: Exception) {} }
        // not in front (Android lets no background app open an activity): a notification opens it
        val nm = ctx.getSystemService(android.app.NotificationManager::class.java)
        if (nm.getNotificationChannel("update") == null)
            nm.createNotificationChannel(android.app.NotificationChannel("update", "App updates", android.app.NotificationManager.IMPORTANCE_DEFAULT))
        val pi = PendingIntent.getActivity(ctx, 2, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(9, android.app.Notification.Builder(ctx, "update").setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Orbit update ready").setContentText("Tap to install the new version")
            .setContentIntent(pi).setAutoCancel(true).build())
    }

    /** The call ended: an update that waited for it goes now. */
    fun afterCall(act: Activity, base: String, token: String) { if (waiting) { waiting = false; look(act, base, token, force = true) } }

    private fun get(url: String, token: String): ByteArray {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 10_000; c.readTimeout = 60_000
        if (token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $token")
        try {
            if (c.responseCode != 200) throw Exception("HTTP ${c.responseCode}")
            return c.inputStream.use { it.readBytes() }
        } finally { c.disconnect() }
    }

    private fun download(act: Activity, base: String, token: String, code: Long) {
        try {
            val apk = File(act.cacheDir, "update.apk")
            apk.writeBytes(get("$base/android/Orbit.apk", token))
            if (act.getSharedPreferences("orbit", Context.MODE_PRIVATE).getBoolean(BLOCKED, false)) {
                main.post { handOff(act, code) }  // (refused here before: straight to the system installer)
                return
            }
            val pi = act.packageManager.packageInstaller
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                setAppPackageName(act.packageName)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            }
            val id = pi.createSession(params)
            pi.openSession(id).use { s ->
                s.openWrite("Orbit.apk", 0, apk.length()).use { out -> apk.inputStream().use { it.copyTo(out) }; s.fsync(out) }
                val done = PendingIntent.getBroadcast(act, 0, Intent(act, InstallReceiver::class.java),
                    PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                s.commit(done.intentSender)
            }
            main.post { NativeCall.log("update handed to the installer", mapOf("build" to code)) }
        } catch (e: Exception) {
            main.post { NativeCall.log("update failed", mapOf("error" to e.message)) }
        } finally { busy = false }
    }
}

/** The installer's answer: the system's question when Android asks one (the first update, or where it may not go silently). */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        when (val st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION") val ask = i.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                ctx.startActivity(ask.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> {}
            else -> {
                val msg = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: ""
                NativeCall.log("update refused", mapOf("status" to st, "message" to msg))
                if (st == PackageInstaller.STATUS_FAILURE_ABORTED && msg.contains("Self update is blocked")) Updater.blocked(ctx)
            }
        }
    }
}

/** Replaced by the new build: a notification opens it (Android closed the old one; it may not open an app itself). */
class UpdatedReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        if (i.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val nm = ctx.getSystemService(android.app.NotificationManager::class.java)
        if (nm.getNotificationChannel("update") == null)
            nm.createNotificationChannel(android.app.NotificationChannel("update", "App updates", android.app.NotificationManager.IMPORTANCE_DEFAULT))
        val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        nm.notify(8, android.app.Notification.Builder(ctx, "update").setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Orbit updated").setContentText("Tap to open the new version")
            .setContentIntent(open).setAutoCancel(true).build())
    }
}
