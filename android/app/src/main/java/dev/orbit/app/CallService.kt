package dev.orbit.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * A call's hold on the device (iOS: the audio background mode and the Live Activity): a foreground service of type
 * microphone, so Android keeps the microphone and the process with the screen off or another app in front; a
 * partial wake lock and a low-latency Wi-Fi lock (a tablet's Wi-Fi naps with the screen off); its notification is the
 * call's control: the session, the time, the phase, End, Mute, Speaker (a phone: the receiver; a tablet has none).
 */
class CallService : Service() {
    private var wake: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent?, flags: Int, startId: Int): Int {
        NativeCall.init(this)  // (a tap on the notification after the app's process was gone: nothing live, it stops)
        when (i?.action) {
            END -> { NativeCall.endedOutside(true, "the notification's End"); return START_NOT_STICKY }
            MUTE -> NativeCall.muteHere(!NativeCall.muted)
            SPEAKER -> NativeCall.setSpeaker(!NativeCall.speaker)
        }
        if (i != null && i.action == null && asked > 0) asked--
        else if (!NativeCall.live && asked == 0) { stopSelf(); return START_NOT_STICKY }
        // Asked to start in front, it must, even when the call has ended meanwhile: Android kills an app whose service
        // was asked and stopped before it did.
        startForeground(ID, notification(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        if (asked > 0) return START_NOT_STICKY  // (another start is on its way: that one decides)
        if (!on || !NativeCall.live) { on = false; stopForeground(STOP_FOREGROUND_REMOVE); stopSelf(); return START_NOT_STICKY }
        if (wake == null) {
            wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "orbit:call").apply { acquire(4 * 3600_000L) }
            wifi = getSystemService(WifiManager::class.java).createWifiLock(WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "orbit:call").apply { acquire() }
        }
        return START_NOT_STICKY
    }

    /** Swiped away from the recent apps: the call ends, as the app does. */
    override fun onTaskRemoved(rootIntent: Intent?) { NativeCall.endedOutside(true, "the app was swiped away") }

    override fun onDestroy() {
        wake?.takeIf { it.isHeld }?.release(); wifi?.takeIf { it.isHeld }?.release()
        wake = null; wifi = null
        super.onDestroy()
    }

    companion object {
        private const val ID = 7
        private const val CHANNEL = "call"
        const val END = "dev.orbit.app.END"
        const val MUTE = "dev.orbit.app.MUTE"
        const val SPEAKER = "dev.orbit.app.SPEAKER"
        var on = false; private set
        private var asked = 0  // (startForegroundService called, its onStartCommand not come yet)

        fun start(ctx: Context) {
            channel(ctx)
            on = true
            asked++
            ctx.startForegroundService(Intent(ctx, CallService::class.java))
        }

        fun update(ctx: Context) {
            if (!on) return
            ctx.getSystemService(NotificationManager::class.java).notify(ID, notification(ctx))
        }

        fun stop(ctx: Context) {
            if (!on) return
            on = false
            if (asked > 0) return  // (not in front yet: it goes there, sees the call over and stops itself)
            ctx.stopService(Intent(ctx, CallService::class.java))
        }

        private fun channel(ctx: Context) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            if (nm.getNotificationChannel(CHANNEL) == null) {
                nm.createNotificationChannel(NotificationChannel(CHANNEL, "Voice call", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "The voice call with an Orbit session: its time, End, Mute, Speaker"
                    setShowBadge(false)
                })
            }
        }

        private fun action(ctx: Context, what: String, label: String, code: Int): Notification.Action {
            val pi = PendingIntent.getService(ctx, code, Intent(ctx, CallService::class.java).setAction(what),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            return Notification.Action.Builder(Icon.createWithResource(ctx, R.drawable.ic_call), label, pi).build()
        }

        private fun notification(ctx: Context): Notification {
            val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val b = Notification.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_call)
                .setContentTitle(NativeCall.name)
                .setContentText(NativeCall.phase + if (NativeCall.muted) " · muted" else "")
                .setContentIntent(open)
                .setOngoing(true)
                .setCategory(Notification.CATEGORY_CALL)
                .setUsesChronometer(true)
                .setWhen(NativeCall.startedAt.takeIf { it > 0 } ?: System.currentTimeMillis())
                .addAction(action(ctx, END, "End", 1))
                .addAction(action(ctx, MUTE, if (NativeCall.muted) "Unmute" else "Mute", 2))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            if (NativeCall.hasEarpiece()) b.addAction(action(ctx, SPEAKER, if (NativeCall.speaker) "Receiver" else "Speaker", 3))
            return b.build()
        }
    }
}
