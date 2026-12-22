package io.github.badfrog18.datacollector

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

// Meldungen der App. Zwei Kanäle, damit sich Alarme und Statusmeldungen in Android getrennt einstellen lassen.
object Notifications {
    const val CH_ALARMS = "alarms"
    const val CH_STATUS = "status"
    private const val ID_OFFLINE = 1
    private const val ID_AUTH = 2

    // Mehrfaches Anlegen schadet nicht, vorhandene Kanäle bleiben wie eingestellt.
    fun ensureChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CH_ALARMS, ctx.getString(R.string.channel_alarms), NotificationManager.IMPORTANCE_HIGH)
                .apply { description = ctx.getString(R.string.channel_alarms_desc) }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_STATUS, ctx.getString(R.string.channel_status), NotificationManager.IMPORTANCE_DEFAULT)
                .apply { description = ctx.getString(R.string.channel_status_desc) }
        )
    }

    // Ab Android 13 braucht es zusätzlich die Erlaubnis zur Laufzeit.
    fun allowed(ctx: Context): Boolean =
        (Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) &&
            NotificationManagerCompat.from(ctx).areNotificationsEnabled()

    private fun openApp(ctx: Context): PendingIntent = PendingIntent.getActivity(
        ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )

    private fun post(ctx: Context, id: Int, channel: String, title: String, text: String, whenMs: Long? = null) {
        if (!allowed(ctx)) return
        ensureChannels(ctx)
        val n = NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(R.drawable.ic_stat)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(openApp(ctx))
            .setAutoCancel(true)
            .setPriority(if (channel == CH_ALARMS) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(if (channel == CH_ALARMS) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_STATUS)
        if (whenMs != null) n.setWhen(whenMs).setShowWhen(true)
        try {
            NotificationManagerCompat.from(ctx).notify(id, n.build())
        } catch (e: SecurityException) {
            // Berechtigung inzwischen entzogen
        }
    }

    /** Stabile Benachrichtigungs-ID je Alarm-Schlüssel (limit:…, anomaly:…, fault:…). */
    // Feste Nummer je Alarm, damit er später wieder entfernt werden kann; ab 1000 wegen der Status-Nummern.
    fun idFor(key: String) = 1000 + (key.hashCode() and 0x3fffffff)

    fun alarm(ctx: Context, key: String, title: String, text: String, sinceMs: Long?) =
        post(ctx, idFor(key), CH_ALARMS, title, text, sinceMs)

    fun cancelAlarm(ctx: Context, key: String) = NotificationManagerCompat.from(ctx).cancel(idFor(key))

    fun offline(ctx: Context, minutes: Long) = post(
        ctx, ID_OFFLINE, CH_STATUS, ctx.getString(R.string.notify_offline_title),
        ctx.getString(R.string.notify_offline_text, minutes)
    )

    fun cancelOffline(ctx: Context) = NotificationManagerCompat.from(ctx).cancel(ID_OFFLINE)

    fun authProblem(ctx: Context, text: String) =
        post(ctx, ID_AUTH, CH_STATUS, ctx.getString(R.string.error_auth_title), text)

    fun cancelAuth(ctx: Context) = NotificationManagerCompat.from(ctx).cancel(ID_AUTH)
}
