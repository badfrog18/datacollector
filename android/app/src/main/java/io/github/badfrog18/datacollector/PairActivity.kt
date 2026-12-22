package io.github.badfrog18.datacollector

import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Kopplung: QR-Code aus der WebUI scannen (bzw. Link öffnen) oder Adresse und Token von Hand eingeben. */
class PairActivity : ComponentActivity() {
    private lateinit var store: Store
    private lateinit var url: EditText
    private lateinit var token: EditText
    private lateinit var status: TextView
    private lateinit var busy: ProgressBar
    private lateinit var connect: Button

    private val scan = registerForActivityResult(ScanContract()) { r ->
        val text = r.contents ?: return@registerForActivityResult
        val p = Pairing.parse(text)
        if (p == null) showStatus(getString(R.string.pair_invalid_qr), true) else confirmAndTest(p)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)
        setContentView(R.layout.activity_pair)
        url = findViewById(R.id.url)
        token = findViewById(R.id.token)
        status = findViewById(R.id.status)
        busy = findViewById(R.id.busy)
        connect = findViewById(R.id.connect)
        findViewById<Button>(R.id.scan).setOnClickListener {
            scan.launch(
                ScanOptions()
                    .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                    .setPrompt(getString(R.string.pair_scan_prompt))
                    .setBeepEnabled(false)
                    .setOrientationLocked(false)
            )
        }
        connect.setOnClickListener {
            val u = Pairing.normalizeUrl(url.text.toString())
            val t = token.text.toString().trim()
            when {
                u == null -> showStatus(getString(R.string.pair_invalid_url), true)
                !Pairing.validToken(t) -> showStatus(getString(R.string.pair_invalid_token), true)
                else -> confirmAndTest(Pairing(u, t, ""))
            }
        }
        store.baseUrl?.let { url.setText(it) }
        handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    private fun handleLink(i: Intent?) {
        val data = i?.data ?: return
        val p = Pairing.parse(data.toString())
        if (p == null) showStatus(getString(R.string.pair_invalid_qr), true) else confirmAndTest(p, fromLink = true)
    }

    /**
     * Bei bestehender Kopplung oder unverschlüsselter Adresse außerhalb des LANs erst nachfragen. Ein Link
     * (datacollector://pair…) kann von jeder Webseite oder App kommen, daher dort immer mit Adresse bestätigen lassen.
     */
    private fun confirmAndTest(p: Pairing, fromLink: Boolean = false) {
        url.setText(p.url)
        val warnings = mutableListOf<String>()
        if (fromLink) warnings += getString(R.string.pair_link_confirm, p.url)
        if (store.paired && store.baseUrl != null) warnings += getString(R.string.pair_replace, store.baseUrl)
        if (p.url.startsWith("http://") && !Pairing.isLocal(p.url)) warnings += getString(R.string.pair_http_public)
        if (warnings.isEmpty()) {
            test(p)
            return
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.pair_title)
            .setMessage(warnings.joinToString("\n\n"))
            .setPositiveButton(R.string.pair_continue) { _, _ -> test(p) }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    // Erst speichern, wenn der Server mit diesem Token geantwortet hat.
    private fun test(p: Pairing) {
        setBusy(true)
        showStatus(getString(R.string.pair_testing, p.url), false)
        lifecycleScope.launch {
            val result = withContext(Dispatchers.IO) {
                try {
                    Result.success(Api(p.url, p.token).getJson("/api/me"))
                } catch (e: Exception) {
                    Result.failure(e)
                }
            }
            setBusy(false)
            result.onSuccess { me ->
                val role = me.optString("role")
                val user = me.optJSONObject("user")?.optString("username").orEmpty()
                if (role !in setOf("admin", "bearbeiter", "betrachter")) {
                    showStatus(getString(R.string.pair_failed, "role"), true)
                    return@onSuccess
                }
                Scheduler.cancelAll(this@PairActivity)
                CookieManager.getInstance().removeAllCookies(null)
                store.pair(p.url, p.token, user, role, p.name)
                if (store.token != p.token) {   // Keystore defekt: lieber ehrlich abbrechen
                    store.unpair()
                    showStatus(getString(R.string.pair_keystore_failed), true)
                    return@onSuccess
                }
                startActivity(Intent(this@PairActivity, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
                finish()
            }.onFailure { e ->
                val msg = when ((e as? ApiException)?.code) {
                    401 -> getString(R.string.pair_rejected)
                    0, null -> getString(R.string.pair_unreachable, e.message ?: "")
                    else -> getString(R.string.pair_failed, e.message ?: "")
                }
                showStatus(msg, true)
            }
        }
    }

    private fun setBusy(b: Boolean) {
        busy.visibility = if (b) View.VISIBLE else View.GONE
        connect.isEnabled = !b
    }

    private fun showStatus(text: String, error: Boolean) {
        status.text = text
        status.setTextColor(getColor(if (error) R.color.error else R.color.text_secondary))
        status.visibility = View.VISIBLE
    }
}
