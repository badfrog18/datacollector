package io.github.badfrog18.datacollector

import java.math.RoundingMode
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale
import kotlin.math.abs

object Format {
    /**
     * Wert wie im Dashboard: dec >= 0 feste Nachkommastellen, -1 = automatisch (je nach Größe 0–3 Stellen).
     * Bool -> „ein/aus“ übernimmt der Aufrufer (Text aus den Ressourcen).
     */
    fun number(v: Double, dec: Int, locale: Locale = Locale.getDefault()): String {
        if (v.isNaN() || v.isInfinite()) return "–"
        val d = if (dec in 0..6) dec else when {
            abs(v) >= 1000 -> 0
            abs(v) >= 100 -> 1
            abs(v) >= 1 -> 2
            v == 0.0 -> 0
            else -> 3
        }
        val pattern = if (d == 0) "#,##0" else "#,##0." + (if (dec in 0..6) "0" else "#").repeat(d)
        return DecimalFormat(pattern, DecimalFormatSymbols.getInstance(locale)).apply { roundingMode = RoundingMode.HALF_UP }.format(v)
    }

    fun withUnit(text: String, unit: String?): String =
        if (unit.isNullOrBlank()) text else "$text $unit"
}

/** Text-Feld aus JSON; null/fehlend -> "" (org.json liefert sonst "null"). */
fun org.json.JSONObject.str(key: String): String = if (isNull(key)) "" else optString(key)
