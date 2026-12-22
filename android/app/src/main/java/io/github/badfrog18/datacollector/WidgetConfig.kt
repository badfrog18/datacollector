package io.github.badfrog18.datacollector

import org.json.JSONArray
import org.json.JSONObject

/** Ein Homescreen-Widget zeigt bis zu 4 Kacheln eines Dashboards. */
data class WidgetConfig(val dashboard: String, val dashboardName: String, val tiles: List<Tile>) {
    data class Tile(val id: String, val label: String, val dec: Int)

    // Kurze Schlüssel, liegt als JSON-Text in den SharedPreferences.
    fun encode(): String = JSONObject()
        .put("d", dashboard).put("n", dashboardName)
        .put("t", JSONArray(tiles.map { JSONObject().put("id", it.id).put("l", it.label).put("dec", it.dec) }))
        .toString()

    companion object {
        const val MAX_TILES = 4

        // Unlesbarer Eintrag = nicht eingerichtet.
        fun decode(s: String?): WidgetConfig? = try {
            if (s == null) null else {
                val o = JSONObject(s)
                val arr = o.getJSONArray("t")
                val tiles = (0 until arr.length()).map {
                    val t = arr.getJSONObject(it)
                    Tile(t.getString("id"), t.optString("l"), t.optInt("dec", -1))
                }
                WidgetConfig(o.getString("d"), o.optString("n"), tiles.take(MAX_TILES))
            }
        } catch (e: Exception) {
            null
        }
    }
}
