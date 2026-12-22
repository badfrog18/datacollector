package io.github.badfrog18.datacollector.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.util.Log
import android.view.View
import android.widget.RemoteViews
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import io.github.badfrog18.datacollector.Api
import io.github.badfrog18.datacollector.ApiException
import io.github.badfrog18.datacollector.Format
import io.github.badfrog18.datacollector.R
import io.github.badfrog18.datacollector.Store
import io.github.badfrog18.datacollector.WidgetConfig
import io.github.badfrog18.datacollector.str
import java.text.DateFormat
import java.util.Date
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Holt je Dashboard einmal /api/dashboards/{id}/live und zeichnet alle Widgets neu.
 * Bei Fehlern bleiben die letzten Werte stehen, darunter steht der Fehler (z. B. „offline“).
 */
class WidgetWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        val s = Store(ctx)
        val ids = widgetIds(ctx)
        val api = Api.from(s)
        if (ids.isEmpty() || api == null) {
            renderAll(ctx)
            return@withContext Result.success()
        }
        val byDash = ids.toList().mapNotNull { id -> s.widgetConfig(id)?.let { id to it } }.groupBy { it.second.dashboard }
        for ((dash, list) in byDash) {
            if (!DASH_ID.matches(dash)) continue
            val cache = try {
                val live = api.getJson("/api/dashboards/$dash/live")
                JSONObject().put("tiles", live.optJSONObject("tiles") ?: JSONObject())
                    .put("at", System.currentTimeMillis())
            } catch (e: ApiException) {
                Log.i(TAG, "Widget-Abfrage fehlgeschlagen (${e.code}): ${e.message}")
                errorCache(s, list.first().first, when (e.code) {
                    0 -> ctx.getString(R.string.widget_offline)
                    401 -> ctx.getString(R.string.widget_auth)
                    403, 404 -> ctx.getString(R.string.widget_missing)
                    else -> "HTTP ${e.code}"
                })
            } catch (e: Exception) {
                errorCache(s, list.first().first, ctx.getString(R.string.widget_offline))
            }
            for ((id, _) in list) s.setWidgetCache(id, cache.toString())
        }
        renderAll(ctx)
        Result.success()
    }

    /** Letzte Werte behalten, nur den Fehler setzen. */
    private fun errorCache(s: Store, id: Int, err: String): JSONObject {
        val old = s.widgetCache(id)?.let { runCatching { JSONObject(it) }.getOrNull() } ?: JSONObject()
        return old.put("error", err)
    }

    companion object {
        private const val TAG = "DcWidget"
        val DASH_ID = Regex("^[0-9a-f]{8}$")
        private val ROWS = listOf(
            Triple(R.id.row1, R.id.label1, R.id.value1),
            Triple(R.id.row2, R.id.label2, R.id.value2),
            Triple(R.id.row3, R.id.label3, R.id.value3),
            Triple(R.id.row4, R.id.label4, R.id.value4),
        )

        fun widgetIds(ctx: Context): IntArray =
            AppWidgetManager.getInstance(ctx).getAppWidgetIds(ComponentName(ctx, ValuesWidget::class.java))

        // Aus dem gespeicherten Stand zeichnen, ohne Netzabfrage.
        fun renderAll(ctx: Context) {
            val mgr = AppWidgetManager.getInstance(ctx)
            val s = Store(ctx)
            for (id in widgetIds(ctx)) mgr.updateAppWidget(id, render(ctx, s, id))
        }

        fun render(ctx: Context, s: Store, id: Int): RemoteViews {
            val rv = RemoteViews(ctx.packageName, R.layout.widget_values)
            val refresh = PendingIntent.getBroadcast(
                ctx, id, Intent(ctx, ValuesWidget::class.java).setAction(ValuesWidget.ACTION_REFRESH),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            )
            rv.setOnClickPendingIntent(R.id.widgetRoot, refresh)
            val cfg = s.widgetConfig(id)
            if (!s.paired || cfg == null) {
                ROWS.forEach { rv.setViewVisibility(it.first, View.GONE) }
                rv.setTextViewText(R.id.title, ctx.getString(R.string.app_name))
                rv.setTextViewText(R.id.footer, ctx.getString(if (!s.paired) R.string.widget_not_paired else R.string.widget_not_configured))
                return rv
            }
            val cache = s.widgetCache(id)?.let { runCatching { JSONObject(it) }.getOrNull() }
            val tiles = cache?.optJSONObject("tiles")
            rv.setTextViewText(R.id.title, cfg.dashboardName)
            ROWS.forEachIndexed { i, (row, label, value) ->
                val t = cfg.tiles.getOrNull(i)
                if (t == null) {
                    rv.setViewVisibility(row, View.GONE)
                    return@forEachIndexed
                }
                rv.setViewVisibility(row, View.VISIBLE)
                rv.setTextViewText(label, t.label)
                rv.setTextViewText(value, valueText(ctx, tiles?.optJSONObject(t.id), t))
            }
            val at = cache?.optLong("at", 0L) ?: 0L
            val time = if (at > 0) DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(at)) else "–"
            val err = cache?.optString("error").orEmpty()
            rv.setTextViewText(R.id.footer, if (err.isNotEmpty()) "$err · $time" else time)
            return rv
        }

        // Text einer Zeile; ⏱ = veraltet, ⚠ = Fehler beim Lesen.
        private fun valueText(ctx: Context, e: JSONObject?, t: WidgetConfig.Tile): String {
            if (e == null) return "–"
            val state = e.optString("state")
            if (state == "missing") return ctx.getString(R.string.state_missing)
            val v = e.opt("value")
            val text = when (v) {
                null, JSONObject.NULL -> "–"
                is Number -> Format.withUnit(Format.number(v.toDouble(), t.dec), e.str("unit"))
                is Boolean -> ctx.getString(if (v) R.string.on else R.string.off)
                else -> v.toString().take(40)
            }
            return when (state) {
                "stale" -> "$text ⏱"
                "error" -> "$text ⚠"
                "stopped" -> ctx.getString(R.string.state_stopped)
                "disabled" -> ctx.getString(R.string.state_disabled)
                else -> text
            }
        }
    }
}
