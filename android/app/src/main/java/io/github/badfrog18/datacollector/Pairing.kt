package io.github.badfrog18.datacollector

import java.net.Inet4Address
import java.net.InetAddress
import java.net.URI
import java.net.URLDecoder

/** Inhalt des QR-Codes aus der WebUI: datacollector://pair?url=…&token=…&name=… */
data class Pairing(val url: String, val token: String, val name: String) {
    companion object {
        private val TOKEN_RX = Regex("^dct_[A-Za-z0-9_-]{20,196}$")

        /** QR-Inhalt bzw. Deep-Link prüfen; null = ungültig. */
        fun parse(text: String?): Pairing? {
            val uri = try {
                URI(text?.trim() ?: return null)
            } catch (e: Exception) {
                return null
            }
            if (!uri.scheme.equals("datacollector", true) || !uri.host.equals("pair", true)) return null
            val q = query(uri.rawQuery ?: return null)
            val url = normalizeUrl(q["url"]) ?: return null
            val token = q["token"]?.takeIf { validToken(it) } ?: return null
            return Pairing(url, token, (q["name"] ?: "").take(80))
        }

        fun validToken(t: String) = TOKEN_RX.matches(t.trim())

        /**
         * Adresse des Servers: nur http/https, Host Pflicht, kein Pfad/Query/Benutzer.
         * Ergebnis ohne abschließenden Schrägstrich, z. B. http://192.168.1.10:8090
         */
        fun normalizeUrl(raw: String?): String? {
            var s = raw?.trim() ?: return null
            if (s.isEmpty() || s.length > 300) return null
            if (!s.contains("://")) s = "http://$s"
            val u = try {
                URI(s)
            } catch (e: Exception) {
                return null
            }
            val scheme = u.scheme?.lowercase() ?: return null
            if (scheme != "http" && scheme != "https") return null
            val host = u.host ?: return null
            if (u.rawUserInfo != null || u.rawQuery != null || u.rawFragment != null) return null
            if (!(u.rawPath.isNullOrEmpty() || u.rawPath == "/")) return null
            val port = if (u.port > 0) ":${u.port}" else ""
            val h = if (host.contains(':') && !host.startsWith("[")) "[$host]" else host
            return "$scheme://${h.lowercase()}$port"
        }

        /** Adresse liegt erkennbar im eigenen Netz (private IP, .local, .lan, .home.arpa, .fritz.box, ohne Punkt). */
        fun isLocal(url: String): Boolean {
            val host = try {
                URI(url).host?.trim('[', ']')?.lowercase()
            } catch (e: Exception) {
                null
            } ?: return false
            if (!host.contains('.') && !host.contains(':')) return true
            if (listOf(".local", ".lan", ".home.arpa", ".fritz.box", ".internal", ".home").any { host.endsWith(it) }) return true
            val ip4 = Regex("^(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})$").matchEntire(host)
            if (ip4 != null) {
                val (a, b) = ip4.destructured.let { (x, y) -> x.toInt() to y.toInt() }
                return a == 10 || a == 127 || (a == 172 && b in 16..31) || (a == 192 && b == 168) ||
                    (a == 100 && b in 64..127) || (a == 169 && b == 254)
            }
            if (host.contains(':')) {   // IPv6-Literal: ULA fc00::/7, Link-Local fe80::/10, ::1
                return try {
                    val ip = InetAddress.getByName(host)
                    ip !is Inet4Address && (ip.isLoopbackAddress || ip.isLinkLocalAddress || ip.isSiteLocalAddress ||
                        (ip.address[0].toInt() and 0xfe) == 0xfc)
                } catch (e: Exception) {
                    false
                }
            }
            return false
        }

        private fun query(raw: String): Map<String, String> = raw.split('&').mapNotNull {
            val i = it.indexOf('=')
            if (i <= 0) null else try {
                URLDecoder.decode(it.substring(0, i), "UTF-8") to URLDecoder.decode(it.substring(i + 1), "UTF-8")
            } catch (e: Exception) {
                null
            }
        }.toMap()
    }
}
