package io.github.badfrog18.datacollector.widget

import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import io.github.badfrog18.datacollector.Api
import io.github.badfrog18.datacollector.ApiException
import io.github.badfrog18.datacollector.PairActivity
import io.github.badfrog18.datacollector.R
import io.github.badfrog18.datacollector.Scheduler
import io.github.badfrog18.datacollector.Store
import io.github.badfrog18.datacollector.WidgetConfig
import io.github.badfrog18.datacollector.str
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Widget einrichten: Dashboard wählen, dann 1–4 seiner Kacheln. */
class WidgetConfigActivity : ComponentActivity() {
    private var widgetId = AppWidgetManager.INVALID_APPWIDGET_ID
    private lateinit var store: Store
    private lateinit var dashSpinner: Spinner
    private lateinit var tileBox: LinearLayout
    private lateinit var status: TextView
    private lateinit var busy: ProgressBar
    private var dashboards: List<JSONObject> = emptyList()
    private val checks = mutableListOf<Pair<CheckBox, WidgetConfig.Tile>>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        widgetId = intent?.extras?.getInt(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
            ?: AppWidgetManager.INVALID_APPWIDGET_ID
        // Abbrechen = Widget nicht anlegen
        setResult(RESULT_CANCELED, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId))
        if (widgetId == AppWidgetManager.INVALID_APPWIDGET_ID) {
            finish()
            return
        }
        store = Store(this)
        setContentView(R.layout.activity_widget_config)
        dashSpinner = findViewById(R.id.dashboard)
        tileBox = findViewById(R.id.tiles)
        status = findViewById(R.id.status)
        busy = findViewById(R.id.busy)
        findViewById<Button>(R.id.save).setOnClickListener { save() }
        if (!store.paired) {
            Toast.makeText(this, R.string.widget_not_paired, Toast.LENGTH_LONG).show()
            startActivity(Intent(this, PairActivity::class.java))
            finish()
            return
        }
        load()
    }

    // Dashboards vom Server holen und eine bestehende Auswahl vorbelegen.
    private fun load() {
        busy.visibility = View.VISIBLE
        lifecycleScope.launch {
            val res = withContext(Dispatchers.IO) { runCatching { Api.from(store)!!.getJson("/api/dashboards") } }
            busy.visibility = View.GONE
            res.onSuccess { o ->
                val items = o.optJSONArray("items")
                dashboards = (0 until (items?.length() ?: 0)).mapNotNull { items!!.optJSONObject(it) }
                    .filter { WidgetWorker.DASH_ID.matches(it.str("id")) }
                if (dashboards.isEmpty()) {
                    status.text = getString(R.string.widget_no_dashboards)
                    status.visibility = View.VISIBLE
                    return@onSuccess
                }
                dashSpinner.adapter = ArrayAdapter(
                    this@WidgetConfigActivity, android.R.layout.simple_spinner_dropdown_item, dashboards.map { it.str("name") }
                )
                val old = store.widgetConfig(widgetId)
                val idx = dashboards.indexOfFirst { it.str("id") == old?.dashboard }.coerceAtLeast(0)
                dashSpinner.setSelection(idx, false)
                showTiles(idx, old)
                dashSpinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                    override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) = showTiles(pos, null)
                    override fun onNothingSelected(p: AdapterView<*>?) {}
                }
            }.onFailure { e ->
                status.text = when ((e as? ApiException)?.code) {
                    401 -> getString(R.string.error_auth)
                    else -> getString(R.string.pair_unreachable, e.message ?: "")
                }
                status.visibility = View.VISIBLE
            }
        }
    }

    // Kacheln des Dashboards zum Anhaken; ohne frühere Auswahl sind die ersten vorgewählt.
    private fun showTiles(pos: Int, old: WidgetConfig?) {
        tileBox.removeAllViews()
        checks.clear()
        val tiles = dashboards.getOrNull(pos)?.optJSONArray("tiles") ?: return
        val preselect = old?.tiles?.map { it.id }?.toSet()
        for (i in 0 until tiles.length()) {
            val t = tiles.optJSONObject(i) ?: continue
            if (t.str("f").isEmpty()) continue   // Kacheln mit mehreren oder ohne Variablen passen nicht ins Widget
            val label = t.str("title").ifEmpty { t.str("f") }
            val tile = WidgetConfig.Tile(t.str("id"), label, t.optInt("dec", -1))
            val cb = CheckBox(this).apply {
                text = if (t.str("title").isNotEmpty()) "$label  (${t.str("c")} / ${t.str("f")})" else "$label  (${t.str("c")})"
                isChecked = preselect?.contains(tile.id) ?: (checks.size < WidgetConfig.MAX_TILES)
                setOnCheckedChangeListener { b, on ->
                    if (on && checks.count { it.first.isChecked } > WidgetConfig.MAX_TILES) {
                        b.isChecked = false
                        Toast.makeText(context, getString(R.string.widget_max, WidgetConfig.MAX_TILES), Toast.LENGTH_SHORT).show()
                    }
                }
            }
            tileBox.addView(cb)
            checks += cb to tile
        }
        // nicht mehr als 4 vorauswählen
        checks.drop(WidgetConfig.MAX_TILES).forEach { if (preselect == null) it.first.isChecked = false }
    }

    private fun save() {
        val d = dashboards.getOrNull(dashSpinner.selectedItemPosition) ?: return
        val chosen = checks.filter { it.first.isChecked }.map { it.second }.take(WidgetConfig.MAX_TILES)
        if (chosen.isEmpty()) {
            Toast.makeText(this, R.string.widget_pick_one, Toast.LENGTH_SHORT).show()
            return
        }
        store.setWidgetConfig(widgetId, WidgetConfig(d.str("id"), d.str("name"), chosen))
        AppWidgetManager.getInstance(this).updateAppWidget(widgetId, WidgetWorker.render(this, store, widgetId))
        Scheduler.apply(this)
        Scheduler.refreshWidgetsNow(this)
        setResult(RESULT_OK, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId))
        finish()
    }
}
