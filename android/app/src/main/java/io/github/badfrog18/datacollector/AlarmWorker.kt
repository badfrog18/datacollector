package io.github.badfrog18.datacollector

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Fragt /api/v1/alarms ab und meldet neue Alarme als Benachrichtigung; beendete Alarme verschwinden.
 * Ist der Server länger als eingestellt nicht erreichbar, kommt einmal „Server nicht erreichbar“.
 */
class AlarmWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        val s = Store(ctx)
        if (!s.paired || !s.alarmsEnabled) return@withContext Result.success()
        val api = Api.from(s)
        if (api == null) {
            notifyAuthOnce(s, ctx.getString(R.string.error_auth))
            return@withContext Result.success()
        }
        val now = System.currentTimeMillis()
        val res = try {
            api.getJson("/api/v1/alarms")
        } catch (e: ApiException) {
            when (e.code) {
                401 -> notifyAuthOnce(s, ctx.getString(R.string.error_auth))
                403 -> notifyAuthOnce(s, ctx.getString(R.string.error_no_alarm_rights))
                else -> offline(s, now)
            }
            Log.i(TAG, "Abfrage fehlgeschlagen (${e.code}): ${e.message}")
            return@withContext Result.success()   // nächster Versuch im nächsten Intervall
        } catch (e: Exception) {
            Log.w(TAG, "Abfrage fehlgeschlagen: ${e.javaClass.simpleName}")
            offline(s, now)
            return@withContext Result.success()
        }
        s.lastOk = now
        if (s.offlineNotified) {
            s.offlineNotified = false
            Notifications.cancelOffline(ctx)
        }
        if (s.authProblemNotified) {
            s.authProblemNotified = false
            Notifications.cancelAuth(ctx)
        }
        handle(ctx, s, res)
        Result.success()
    }

    // Nur neue Alarme melden, bekannte nicht wiederholen; Meldungen beendeter Alarme verschwinden.
    private fun handle(ctx: Context, s: Store, res: JSONObject) {
        val arr = res.optJSONArray("alarms") ?: return
        val known = s.knownAlarms
        val current = HashSet<String>()
        for (i in 0 until arr.length()) {
            val a = arr.optJSONObject(i) ?: continue
            val key = a.optString("key").takeIf { it.isNotEmpty() } ?: continue
            current += key
            if (key in known) continue
            val (title, text) = AlarmText.of(ctx, a)
            val since = a.optDouble("since", Double.NaN).takeIf { !it.isNaN() }?.let { (it * 1000).toLong() }
            Notifications.alarm(ctx, key, title, text, since)
        }
        for (gone in known - current) Notifications.cancelAlarm(ctx, gone)
        s.knownAlarms = current
    }

    // Kurze Aussetzer sind normal, daher erst nach der eingestellten Zeit melden und dann nur einmal.
    private fun offline(s: Store, now: Long) {
        val limit = s.offlineAlertMin
        if (limit <= 0 || s.offlineNotified) return
        val last = s.lastOk.takeIf { it > 0 } ?: now.also { s.lastOk = it }
        val mins = (now - last) / 60_000
        if (mins >= limit) {
            Notifications.offline(applicationContext, mins)
            s.offlineNotified = true
        }
    }

    // Token abgelaufen oder widerrufen: einmal melden, nicht bei jeder Abfrage.
    private fun notifyAuthOnce(s: Store, text: String) {
        if (s.authProblemNotified) return
        Notifications.authProblem(applicationContext, text)
        s.authProblemNotified = true
    }

    companion object {
        private const val TAG = "DcAlarms"
    }
}

// Alarmtexte, getrennt vom Worker und ohne Zustand.
object AlarmText {
    /** Titel und Text einer Meldung aus einem Eintrag von /api/v1/alarms. */
    fun of(ctx: Context, a: JSONObject): Pair<String, String> {
        val name = a.optString("name")
        val title = when (a.optString("kind")) {
            "fault" -> ctx.getString(R.string.alarm_fault_title, name)
            "anomaly" -> ctx.getString(R.string.alarm_anomaly_title, name)
            else -> ctx.getString(R.string.alarm_limit_title, name)
        }
        val parts = mutableListOf<String>()
        val conn = a.optString("connection").takeIf { it.isNotEmpty() && !a.isNull("connection") }
        val variable = a.optString("variable").takeIf { it.isNotEmpty() && !a.isNull("variable") }
        if (variable != null) {
            val v = a.opt("value")
            val vs = when (v) {
                null, JSONObject.NULL -> "–"
                is Number -> Format.withUnit(Format.number(v.toDouble(), -1), a.str("unit"))
                is Boolean -> ctx.getString(if (v) R.string.on else R.string.off)
                else -> v.toString()
            }
            parts += "$variable${if (conn != null) " ($conn)" else ""} = $vs"
        }
        a.optString("detail").takeIf { it.isNotEmpty() && !a.isNull("detail") }?.let { parts += it }
        return title to parts.joinToString("\n").ifEmpty { name }
    }
}
