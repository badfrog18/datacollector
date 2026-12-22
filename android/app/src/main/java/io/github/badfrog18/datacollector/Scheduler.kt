package io.github.badfrog18.datacollector

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import io.github.badfrog18.datacollector.widget.WidgetWorker
import java.util.concurrent.TimeUnit

/** Hintergrundabfragen per WorkManager (ohne Google-Dienste, akkuschonend: mindestens 15 min, nur mit Netz). */
object Scheduler {
    private const val ALARMS = "alarms"
    private const val WIDGETS = "widgets"
    private const val WIDGETS_NOW = "widgets_now"
    private const val ALARMS_NOW = "alarms_now"

    private val net = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    // Hintergrundabfragen an die Einstellungen anpassen; darf jederzeit wieder aufgerufen werden.
    fun apply(ctx: Context) {
        val s = Store(ctx)
        val wm = WorkManager.getInstance(ctx)
        if (s.paired && s.alarmsEnabled) {
            val req = PeriodicWorkRequestBuilder<AlarmWorker>(s.alarmIntervalMin.toLong(), TimeUnit.MINUTES)
                .setConstraints(net).build()
            wm.enqueueUniquePeriodicWork(ALARMS, ExistingPeriodicWorkPolicy.UPDATE, req)
        } else {
            wm.cancelUniqueWork(ALARMS)
        }
        if (s.paired && WidgetWorker.widgetIds(ctx).isNotEmpty()) {
            val req = PeriodicWorkRequestBuilder<WidgetWorker>(15, TimeUnit.MINUTES).setConstraints(net).build()
            wm.enqueueUniquePeriodicWork(WIDGETS, ExistingPeriodicWorkPolicy.KEEP, req)
        } else {
            wm.cancelUniqueWork(WIDGETS)
        }
    }

    // Einmal sofort, unabhängig vom Intervall.
    fun checkAlarmsNow(ctx: Context) {
        WorkManager.getInstance(ctx).enqueueUniqueWork(
            ALARMS_NOW, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<AlarmWorker>().setConstraints(net).build()
        )
    }

    // Ohne Netz-Bedingung, damit das Widget auch „offline“ anzeigen kann.
    fun refreshWidgetsNow(ctx: Context) {
        WorkManager.getInstance(ctx).enqueueUniqueWork(
            WIDGETS_NOW, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<WidgetWorker>().build()
        )
    }

    fun cancelAll(ctx: Context) {
        WorkManager.getInstance(ctx).cancelAllWork()
    }
}
