package io.github.badfrog18.datacollector

import android.Manifest
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.webkit.CookieManager
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.Spinner
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import io.github.badfrog18.datacollector.widget.WidgetWorker

// Einstellungen: gekoppelter Server, Alarm-Abfrage und Trennen. Betrachter dürfen keine Alarme abfragen.
class SettingsActivity : ComponentActivity() {
    private lateinit var store: Store
    private lateinit var alarms: Switch
    private val intervals = listOf(15, 30, 60, 180)
    private val offlineLimits = listOf(0, 30, 60, 180, 720)

    private val notifPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (!ok) {
            Toast.makeText(this, R.string.notify_permission_denied, Toast.LENGTH_LONG).show()
            alarms.isChecked = false
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)
        setContentView(R.layout.activity_settings)
        actionBar?.setDisplayHomeAsUpEnabled(true)

        findViewById<TextView>(R.id.server).text = getString(
            R.string.settings_server, store.baseUrl ?: "–", store.userName.ifEmpty { "–" }, roleLabel(store.role),
            store.tokenName.ifEmpty { "–" }
        )
        findViewById<TextView>(R.id.version).text = getString(R.string.settings_version, BuildConfig.VERSION_NAME)

        alarms = findViewById(R.id.alarms)
        val viewer = store.role == "betrachter"
        alarms.isEnabled = !viewer
        findViewById<TextView>(R.id.alarmsViewer).visibility = if (viewer) android.view.View.VISIBLE else android.view.View.GONE
        alarms.isChecked = store.alarmsEnabled && !viewer
        alarms.setOnCheckedChangeListener { _, on ->
            store.alarmsEnabled = on
            if (on && Build.VERSION.SDK_INT >= 33 && !Notifications.allowed(this)) {
                notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
            Scheduler.apply(this)
            if (on) Scheduler.checkAlarmsNow(this)
        }

        spinner(R.id.interval, intervals.map { getString(R.string.minutes, it) }, intervals.indexOf(store.alarmIntervalMin)) {
            store.alarmIntervalMin = intervals[it]
            Scheduler.apply(this)
        }
        spinner(R.id.offline, offlineLimits.map { if (it == 0) getString(R.string.never) else getString(R.string.minutes, it) },
            offlineLimits.indexOf(store.offlineAlertMin)) {
            store.offlineAlertMin = offlineLimits[it]
        }

        findViewById<Button>(R.id.checkNow).setOnClickListener {
            Scheduler.checkAlarmsNow(this)
            Scheduler.refreshWidgetsNow(this)
            Toast.makeText(this, R.string.check_started, Toast.LENGTH_SHORT).show()
        }
        findViewById<Button>(R.id.notifySettings).setOnClickListener {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        }
        findViewById<Button>(R.id.ntfy).setOnClickListener {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(NTFY_DOCS)))
        }
        // Lizenztexte der Bibliotheken liegen als Datei in der App, damit sie auch ohne Server lesbar sind
        findViewById<Button>(R.id.licenses).setOnClickListener {
            val text = assets.open("licenses.txt").bufferedReader().use { it.readText() }
            AlertDialog.Builder(this)
                .setTitle(R.string.settings_licenses)
                .setMessage(text)
                .setPositiveButton(android.R.string.ok, null)
                .show()
        }
        findViewById<Button>(R.id.repair).setOnClickListener {
            startActivity(Intent(this, PairActivity::class.java))
        }
        findViewById<Button>(R.id.unpair).setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle(R.string.unpair)
                .setMessage(R.string.unpair_confirm)
                .setPositiveButton(R.string.unpair) { _, _ ->
                    Scheduler.cancelAll(this)
                    CookieManager.getInstance().removeAllCookies(null)
                    store.unpair()
                    WidgetWorker.renderAll(this)
                    startActivity(Intent(this, PairActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
                    finish()
                }
                .setNegativeButton(android.R.string.cancel, null)
                .show()
        }
    }

    private fun roleLabel(r: String) = when (r) {
        "admin" -> getString(R.string.role_admin)
        "bearbeiter" -> getString(R.string.role_editor)
        "betrachter" -> getString(R.string.role_viewer)
        else -> r
    }

    private fun spinner(id: Int, items: List<String>, selected: Int, onPick: (Int) -> Unit) {
        val sp = findViewById<Spinner>(id)
        sp.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, items)
        sp.setSelection(if (selected >= 0) selected else 0, false)
        sp.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: android.view.View?, pos: Int, id: Long) = onPick(pos)
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
    }

    override fun onNavigateUp(): Boolean {
        finish()
        return true
    }

    companion object {
        const val NTFY_DOCS = "https://docs.ntfy.sh/subscribe/phone/"
    }
}
