package io.github.badfrog18.datacollector

import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingTest {
    private val tok = "dct_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0-_x"

    @Test
    fun parsesQrFromWebUi() {
        val p = Pairing.parse("datacollector://pair?url=http%3A%2F%2F192.168.178.60%3A8090&token=$tok&name=Handy%20Manuel")!!
        assertEquals("http://192.168.178.60:8090", p.url)
        assertEquals(tok, p.token)
        assertEquals("Handy Manuel", p.name)
    }

    @Test
    fun rejectsForeignOrBroken() {
        assertNull(Pairing.parse("https://example.com/?url=http://x&token=$tok"))
        assertNull(Pairing.parse("datacollector://pair?url=ftp%3A%2F%2Fx&token=$tok"))
        assertNull(Pairing.parse("datacollector://pair?url=http%3A%2F%2Fx&token=abc"))
        assertNull(Pairing.parse("datacollector://pair?token=$tok"))
        assertNull(Pairing.parse("datacollector://pair?url=http%3A%2F%2Fuser%3Apw%40x&token=$tok"))
        assertNull(Pairing.parse("datacollector://pair?url=javascript%3Aalert(1)&token=$tok"))
        assertNull(Pairing.parse(null))
        assertNull(Pairing.parse("kein qr"))
    }

    @Test
    fun normalizesUrl() {
        assertEquals("http://tower:8090", Pairing.normalizeUrl("tower:8090"))
        assertEquals("https://dc.example.org", Pairing.normalizeUrl(" HTTPS://DC.example.org/ "))
        assertEquals("http://[fd00::1]:8090", Pairing.normalizeUrl("http://[fd00::1]:8090"))
        assertNull(Pairing.normalizeUrl("http://x/sub"))
        assertNull(Pairing.normalizeUrl("http://x/?a=1"))
        assertNull(Pairing.normalizeUrl(""))
    }

    @Test
    fun detectsLocalAddresses() {
        assertTrue(Pairing.isLocal("http://192.168.178.60:8090"))
        assertTrue(Pairing.isLocal("http://10.0.0.5"))
        assertTrue(Pairing.isLocal("http://172.20.1.1"))
        assertTrue(Pairing.isLocal("http://100.101.1.1"))      // Tailscale/CGNAT
        assertTrue(Pairing.isLocal("http://tower:8090"))
        assertTrue(Pairing.isLocal("http://tower.local:8090"))
        assertTrue(Pairing.isLocal("http://[fd00::1]:8090"))
        assertFalse(Pairing.isLocal("http://172.32.0.1"))
        assertFalse(Pairing.isLocal("http://dc.example.org"))
        assertFalse(Pairing.isLocal("http://8.8.8.8"))
    }

    @Test
    fun formatsNumbers() {
        assertEquals("1.235", Format.number(1234.5, -1, Locale.GERMANY))
        assertEquals("12,35", Format.number(12.346, -1, Locale.GERMANY))
        assertEquals("12,3", Format.number(12.3, -1, Locale.GERMANY))
        assertEquals("0,013", Format.number(0.0126, -1, Locale.GERMANY))
        assertEquals("1,50", Format.number(1.5, 2, Locale.GERMANY))
        assertEquals("–", Format.number(Double.NaN, 1))
        assertEquals("5 kW", Format.withUnit("5", "kW"))
        assertEquals("5", Format.withUnit("5", ""))
    }

    @Test
    fun widgetConfigRoundTrip() {
        val c = WidgetConfig("0a1b2c3d", "Haus", listOf(WidgetConfig.Tile("aaaa0001", "PV", 1), WidgetConfig.Tile("aaaa0002", "Zisterne", -1)))
        assertEquals(c, WidgetConfig.decode(c.encode()))
        assertNull(WidgetConfig.decode("{kaputt"))
    }
}
