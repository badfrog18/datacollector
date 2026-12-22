package io.github.badfrog18.datacollector

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/** Fehler vom Server (code = HTTP-Status) oder Netzwerk (code = 0). */
// code = HTTP-Status, 0 = Server nicht erreicht.
class ApiException(val code: Int, message: String) : IOException(message)

/**
 * Minimaler REST-Client für den gekoppelten Server. Spricht nur mit [base]; Weiterleitungen werden
 * nicht verfolgt, damit das Token nie an einen anderen Host geht.
 */
class Api(private val base: String, private val token: String) {

    fun getJson(path: String): JSONObject {
        require(path.startsWith("/")) { "Pfad muss mit / beginnen" }
        val con = (URL(base + path).openConnection() as HttpURLConnection).apply {
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = READ_TIMEOUT_MS
            instanceFollowRedirects = false
            useCaches = false
            setRequestProperty("Authorization", "Bearer $token")
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "Datencollector-Android/${BuildConfig.VERSION_NAME}")
        }
        try {
            val code = try {
                con.responseCode
            } catch (e: IOException) {
                throw ApiException(0, e.message ?: e.javaClass.simpleName)
            }
            val stream = if (code in 200..299) con.inputStream else con.errorStream
            val body = stream?.use { s ->
                val bytes = s.readNBytesCompat(MAX_BODY)
                String(bytes, Charsets.UTF_8)
            } ?: ""
            if (code !in 200..299) {
                val detail = try {
                    JSONObject(body).optString("detail")
                } catch (e: Exception) {
                    ""
                }
                throw ApiException(code, detail.ifBlank { "HTTP $code" }.take(200))
            }
            return try {
                JSONObject(body)
            } catch (e: Exception) {
                throw ApiException(code, "Keine gültige Antwort (kein JSON) – richtige Adresse?")
            }
        } finally {
            con.disconnect()
        }
    }

    companion object {
        const val CONNECT_TIMEOUT_MS = 8_000
        const val READ_TIMEOUT_MS = 15_000
        private const val MAX_BODY = 2 * 1024 * 1024

        fun from(store: Store): Api? {
            val b = store.baseUrl ?: return null
            val t = store.token ?: return null
            return Api(b, t)
        }
    }
}

/** InputStream.readNBytes gibt es erst ab API 33; begrenzt die Antwortgröße. */
// Höchstens max Bytes lesen; readNBytes gibt es erst in neueren Android-Versionen.
private fun java.io.InputStream.readNBytesCompat(max: Int): ByteArray {
    val out = java.io.ByteArrayOutputStream()
    val buf = ByteArray(8192)
    while (out.size() < max) {
        val n = read(buf, 0, minOf(buf.size, max - out.size()))
        if (n < 0) break
        out.write(buf, 0, n)
    }
    return out.toByteArray()
}
