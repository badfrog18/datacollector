package io.github.badfrog18.datacollector.widget

import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import io.github.badfrog18.datacollector.Scheduler
import io.github.badfrog18.datacollector.Store

/** Homescreen-Widget mit 1–4 Werten aus einem Dashboard. Tippen = aktualisieren. */
class ValuesWidget : AppWidgetProvider() {

    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        WidgetWorker.renderAll(ctx)          // sofort letzten Stand zeigen
        Scheduler.apply(ctx)
        Scheduler.refreshWidgetsNow(ctx)
    }

    override fun onDeleted(ctx: Context, ids: IntArray) {
        val s = Store(ctx)
        ids.forEach { s.removeWidget(it) }
    }

    override fun onDisabled(ctx: Context) {
        Scheduler.apply(ctx)                 // keine Widgets mehr -> periodische Abfrage beenden
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        super.onReceive(ctx, intent)
        if (intent.action == ACTION_REFRESH) Scheduler.refreshWidgetsNow(ctx)
    }

    companion object {
        const val ACTION_REFRESH = "io.github.badfrog18.datacollector.WIDGET_REFRESH"
    }
}
