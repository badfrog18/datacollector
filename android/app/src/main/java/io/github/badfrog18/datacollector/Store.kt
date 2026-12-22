package io.github.badfrog18.datacollector

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.util.Log
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Einstellungen und gekoppelter Server.
 *
 * Das API-Token liegt AES-GCM-verschlüsselt in den SharedPreferences; der Schlüssel wird im Android Keystore
 * erzeugt und verlässt das Gerät nie (keine Sicherung, kein Export). Geht der Schlüssel verloren
 * (z. B. Sperrbildschirm zurückgesetzt), ist die Kopplung ungültig und muss neu gemacht werden.
 */
class Store(context: Context) {
    private val app = context.applicationContext
    private val p: SharedPreferences = app.getSharedPreferences("dc", Context.MODE_PRIVATE)

    val paired: Boolean get() = baseUrl != null && token != null

    var baseUrl: String?
        get() = p.getString(K_URL, null)
        private set(v) = p.edit().putString(K_URL, v).apply()

    // null = nicht gekoppelt oder nicht mehr entschlüsselbar.
    val token: String?
        get() {
            val enc = p.getString(K_TOKEN, null) ?: return null
            return try {
                decrypt(enc)
            } catch (e: Exception) {
                Log.w(TAG, "Token nicht entschlüsselbar, Kopplung ungültig: ${e.javaClass.simpleName}")
                null
            }
        }

    var userName: String
        get() = p.getString(K_USER, "") ?: ""
        set(v) = p.edit().putString(K_USER, v).apply()

    /** admin | bearbeiter | betrachter */
    var role: String
        get() = p.getString(K_ROLE, "") ?: ""
        set(v) = p.edit().putString(K_ROLE, v).apply()

    var tokenName: String
        get() = p.getString(K_TOKEN_NAME, "") ?: ""
        set(v) = p.edit().putString(K_TOKEN_NAME, v).apply()

    var lastPage: String
        get() = p.getString(K_PAGE, "/dashboard") ?: "/dashboard"
        set(v) = p.edit().putString(K_PAGE, v).apply()

    var alarmsEnabled: Boolean
        get() = p.getBoolean(K_ALARMS, false)
        set(v) = p.edit().putBoolean(K_ALARMS, v).apply()

    /** Abfrage-Intervall der Alarme in Minuten (WorkManager: mindestens 15). */
    var alarmIntervalMin: Int
        get() = p.getInt(K_INTERVAL, 15).coerceIn(15, 24 * 60)
        set(v) = p.edit().putInt(K_INTERVAL, v.coerceIn(15, 24 * 60)).apply()

    /** Nach so vielen Minuten ohne Antwort meldet die App „Server nicht erreichbar“ (0 = nie). */
    var offlineAlertMin: Int
        get() = p.getInt(K_OFFLINE, 60)
        set(v) = p.edit().putInt(K_OFFLINE, v.coerceAtLeast(0)).apply()

    // Schon gemeldete Alarme, damit jeder nur einmal erscheint.
    var knownAlarms: Set<String>
        get() = p.getStringSet(K_KNOWN, emptySet()) ?: emptySet()
        set(v) = p.edit().putStringSet(K_KNOWN, HashSet(v)).apply()

    // Letzte Antwort des Servers (ms), Grundlage für „Server nicht erreichbar“.
    var lastOk: Long
        get() = p.getLong(K_LAST_OK, 0L)
        set(v) = p.edit().putLong(K_LAST_OK, v).apply()

    var offlineNotified: Boolean
        get() = p.getBoolean(K_OFFLINE_N, false)
        set(v) = p.edit().putBoolean(K_OFFLINE_N, v).apply()

    var authProblemNotified: Boolean
        get() = p.getBoolean(K_AUTH_N, false)
        set(v) = p.edit().putBoolean(K_AUTH_N, v).apply()

    // Neue Kopplung speichern und den Merkzustand der vorherigen zurücksetzen.
    fun pair(url: String, token: String, user: String, role: String, tokenName: String) {
        p.edit()
            .putString(K_URL, url)
            .putString(K_TOKEN, encrypt(token))
            .putString(K_USER, user)
            .putString(K_ROLE, role)
            .putString(K_TOKEN_NAME, tokenName)
            .putString(K_PAGE, "/dashboard")
            .putStringSet(K_KNOWN, emptySet())
            .putLong(K_LAST_OK, System.currentTimeMillis())
            .putBoolean(K_OFFLINE_N, false)
            .putBoolean(K_AUTH_N, false)
            .apply()
    }

    // Alles löschen, auch den Schlüssel im Keystore.
    fun unpair() {
        p.edit().clear().apply()
        try {
            KeyStore.getInstance(KEYSTORE).apply { load(null) }.deleteEntry(KEY_ALIAS)
        } catch (e: Exception) {
            Log.w(TAG, "Schlüssel nicht gelöscht: ${e.javaClass.simpleName}")
        }
    }

    // ---------- Widgets: je Widget Dashboard + bis zu 4 Kacheln ----------
    fun widgetConfig(id: Int): WidgetConfig? = WidgetConfig.decode(p.getString("w_$id", null))
    fun setWidgetConfig(id: Int, c: WidgetConfig) = p.edit().putString("w_$id", c.encode()).apply()
    fun widgetCache(id: Int): String? = p.getString("wc_$id", null)
    fun setWidgetCache(id: Int, json: String) = p.edit().putString("wc_$id", json).apply()
    fun removeWidget(id: Int) = p.edit().remove("w_$id").remove("wc_$id").apply()

    // ---------- Keystore ----------
    // Schlüssel aus dem Keystore, beim ersten Mal erzeugen.
    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (ks.getEntry(KEY_ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    // Ergebnis = IV + verschlüsselte Daten; der IV ist jedes Mal neu und nicht geheim.
    private fun encrypt(plain: String): String {
        val c = Cipher.getInstance(TRANSFORM)
        c.init(Cipher.ENCRYPT_MODE, key())
        val out = c.iv + c.doFinal(plain.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(out, Base64.NO_WRAP)
    }

    private fun decrypt(enc: String): String {
        val raw = Base64.decode(enc, Base64.NO_WRAP)
        require(raw.size > IV_LEN)
        val c = Cipher.getInstance(TRANSFORM)
        c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, IV_LEN))
        return String(c.doFinal(raw, IV_LEN, raw.size - IV_LEN), Charsets.UTF_8)
    }

    companion object {
        private const val TAG = "DcStore"
        private const val KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "dc_token_key"
        private const val TRANSFORM = "AES/GCM/NoPadding"
        private const val IV_LEN = 12
        private const val K_URL = "url"
        private const val K_TOKEN = "token"
        private const val K_USER = "user"
        private const val K_ROLE = "role"
        private const val K_TOKEN_NAME = "token_name"
        private const val K_PAGE = "page"
        private const val K_ALARMS = "alarms"
        private const val K_INTERVAL = "alarm_interval"
        private const val K_OFFLINE = "offline_min"
        private const val K_KNOWN = "known_alarms"
        private const val K_LAST_OK = "last_ok"
        private const val K_OFFLINE_N = "offline_notified"
        private const val K_AUTH_N = "auth_notified"
    }
}
