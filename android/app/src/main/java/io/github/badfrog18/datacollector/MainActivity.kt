package io.github.badfrog18.datacollector

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback

/**
 * Dashboard, Ansichten (Betrachter) und Weboberfläche des gekoppelten Datencollectors in einer WebView.
 * Anmeldung über das API-Token als Cookie dc_app (nur für den gekoppelten Host, HttpOnly).
 */
class MainActivity : ComponentActivity() {
    private lateinit var store: Store
    private lateinit var web: WebView
    private lateinit var errorBox: View
    private lateinit var errorText: TextView
    private lateinit var progress: ProgressBar
    private var base = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)
        if (!store.paired) {
            startActivity(Intent(this, PairActivity::class.java))
            finish()
            return
        }
        base = store.baseUrl!!
        setContentView(R.layout.activity_main)
        web = findViewById(R.id.web)
        errorBox = findViewById(R.id.errorBox)
        errorText = findViewById(R.id.errorText)
        progress = findViewById(R.id.progress)
        findViewById<Button>(R.id.retry).setOnClickListener { load(store.lastPage) }
        setupWebView()
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else finish()
            }
        })
        Notifications.ensureChannels(this)
        Scheduler.apply(this)
        if (savedInstanceState != null) web.restoreState(savedInstanceState) else load(store.lastPage)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (::web.isInitialized) web.saveState(outState)
    }

    // WebView so eng wie möglich: kein Dateizugriff, keine Fenster, keine gemischten Inhalte.
    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        setAuthCookie()
        web.settings.apply {
            javaScriptEnabled = true          // die WebUI ist eine JavaScript-Seite
            domStorageEnabled = true          // localStorage (Spracheinstellung, eingeklappte Gruppen …)
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            javaScriptCanOpenWindowsAutomatically = false
            userAgentString = "$userAgentString Datencollector-Android/${BuildConfig.VERSION_NAME}"
        }
        web.setDownloadListener { _, _, _, _, _ ->
            Toast.makeText(this, R.string.download_unsupported, Toast.LENGTH_LONG).show()
        }
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (!sameOrigin(url)) {   // fremde Seiten (Grafana, Doku …) im Browser öffnen, ohne Token
                    openExternal(url)
                    return true
                }
                if (url.path == "/login" || url.path == "/einrichtung") {
                    showAuthProblem()
                    return true
                }
                return false
            }

            override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                progress.visibility = View.VISIBLE
            }

            override fun onPageFinished(view: WebView, url: String) {
                progress.visibility = View.GONE
                val u = Uri.parse(url)
                if (sameOrigin(u) && u.path in PAGES) store.lastPage = u.path!!
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) showError(getString(R.string.error_unreachable, base, error.description))
            }
        }
    }

    // Die WebUI meldet sich mit dem App-Token per Cookie an. HttpOnly, damit Skripte der Seite es nicht lesen
    // können.
    private fun setAuthCookie() {
        val cm = CookieManager.getInstance()
        cm.setAcceptCookie(true)
        cm.setAcceptThirdPartyCookies(web, false)
        val token = store.token
        if (token == null) {
            showAuthProblem()
            return
        }
        val secure = if (base.startsWith("https://")) "; Secure" else ""
        cm.setCookie(base, "dc_app=$token; Path=/; HttpOnly; SameSite=Strict$secure")
        cm.flush()
    }

    // Nur Seiten des gekoppelten Servers bleiben in der App. Fehlender Port = Standardport des Schemas.
    private fun sameOrigin(u: Uri): Boolean {
        val b = Uri.parse(base)
        return u.scheme == b.scheme && u.host.equals(b.host, true) && effPort(u) == effPort(b)
    }

    private fun effPort(u: Uri) = if (u.port != -1) u.port else if (u.scheme == "https") 443 else 80

    // Fremde Links im Browser öffnen, aber nur harmlose Schemas (kein intent: oder file:).
    private fun openExternal(u: Uri) {
        if (u.scheme != "http" && u.scheme != "https" && u.scheme != "mailto") return
        try {
            startActivity(Intent(Intent.ACTION_VIEW, u))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, u.toString(), Toast.LENGTH_LONG).show()
        }
    }

    // Nur bekannte Seiten laden, alles andere führt zum Dashboard.
    private fun load(path: String) {
        errorBox.visibility = View.GONE
        web.visibility = View.VISIBLE
        web.loadUrl(base + (if (path in PAGES) path else "/dashboard"))
    }

    private fun showError(msg: String) {
        progress.visibility = View.GONE
        web.visibility = View.INVISIBLE
        errorText.text = msg
        errorBox.visibility = View.VISIBLE
    }

    // Token gilt nicht mehr: erklären und neu koppeln anbieten.
    private fun showAuthProblem() {
        showError(getString(R.string.error_auth))
        AlertDialog.Builder(this)
            .setTitle(R.string.error_auth_title)
            .setMessage(R.string.error_auth)
            .setPositiveButton(R.string.pair_again) { _, _ ->
                startActivity(Intent(this, PairActivity::class.java))
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    override fun onCreateOptionsMenu(menu: Menu): Boolean {
        menuInflater.inflate(R.menu.main, menu)
        menu.findItem(R.id.nav_ui).isVisible = store.role != "betrachter"
        return true
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        when (item.itemId) {
            R.id.nav_dashboard -> load("/dashboard")
            R.id.nav_views -> load("/ansicht")
            R.id.nav_ui -> load("/")
            R.id.reload -> if (errorBox.visibility == View.VISIBLE) load(store.lastPage) else web.reload()
            R.id.settings -> startActivity(Intent(this, SettingsActivity::class.java))
            else -> return super.onOptionsItemSelected(item)
        }
        return true
    }

    companion object {
        private val PAGES = setOf("/dashboard", "/ansicht", "/")
    }
}
