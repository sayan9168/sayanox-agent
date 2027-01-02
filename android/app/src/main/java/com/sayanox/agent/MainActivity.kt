package com.sayanox.agent

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Environment
import android.provider.Settings
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity(), TextToSpeech.OnInitListener {

    private lateinit var webView: WebView
    private var tts: TextToSpeech? = null
    private var ttsReady: Boolean = false
    private val httpExecutor = Executors.newCachedThreadPool()

    private val speechLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val matches = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            val text = matches?.firstOrNull().orEmpty()
            val escaped = JSONObject.quote(text)
            webView.post {
                webView.evaluateJavascript(
                    "window.onSayanoxVoiceResult && window.onSayanoxVoiceResult($escaped);",
                    null
                )
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        tts = TextToSpeech(this, this)

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0B0F19"))
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.allowFileAccess = true
            settings.allowContentAccess = true
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            settings.cacheMode = WebSettings.LOAD_DEFAULT
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
            addJavascriptInterface(SayanoxBridge(), "SayanoxNative")
        }

        setContentView(webView)

        ViewCompat.setOnApplyWindowInsetsListener(webView) { view, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            view.setPadding(systemBars.left, systemBars.top, systemBars.right, systemBars.bottom)
            insets
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        webView.loadUrl("file:///android_asset/www/index.html")
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            ttsReady = true
            tts?.language = Locale.US
        }
    }

    override fun onDestroy() {
        httpExecutor.shutdownNow()
        tts?.stop()
        tts?.shutdown()
        webView.destroy()
        super.onDestroy()
    }

    inner class SayanoxBridge {

        @JavascriptInterface
        fun speak(text: String, lang: String) {
            runOnUiThread {
                if (!ttsReady) {
                    Toast.makeText(this@MainActivity, "TTS initializing…", Toast.LENGTH_SHORT).show()
                    return@runOnUiThread
                }
                val locale = when (lang.lowercase(Locale.ROOT)) {
                    "bn", "bn-in", "bn-bd" -> Locale("bn", "IN")
                    else -> Locale.US
                }
                val availability = tts?.isLanguageAvailable(locale) ?: TextToSpeech.LANG_NOT_SUPPORTED
                if (availability >= TextToSpeech.LANG_AVAILABLE) {
                    tts?.language = locale
                } else {
                    tts?.language = Locale.US
                }
                tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "sayanox_utt")
            }
        }

        @JavascriptInterface
        fun stopSpeaking() {
            runOnUiThread {
                tts?.stop()
            }
        }

        @JavascriptInterface
        fun startListening(lang: String) {
            runOnUiThread {
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(
                        RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                        RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                    )
                    val code = when (lang.lowercase(Locale.ROOT)) {
                        "bn", "bn-in", "bn-bd" -> "bn-IN"
                        else -> "en-US"
                    }
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, code)
                    putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak to Sayanox Agent…")
                }
                try {
                    speechLauncher.launch(intent)
                } catch (e: Exception) {
                    Toast.makeText(
                        this@MainActivity,
                        "Voice recognition not available on this device",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }

        @JavascriptInterface
        fun copyText(text: String) {
            runOnUiThread {
                val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                clipboard.setPrimaryClip(ClipData.newPlainText("Sayanox Agent", text))
                Toast.makeText(this@MainActivity, "Copied", Toast.LENGTH_SHORT).show()
            }
        }

        @JavascriptInterface
        fun shareText(text: String) {
            runOnUiThread {
                val sendIntent = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, text)
                }
                startActivity(Intent.createChooser(sendIntent, "Share from Sayanox Agent"))
            }
        }

        @JavascriptInterface
        fun toast(message: String) {
            runOnUiThread {
                Toast.makeText(this@MainActivity, message, Toast.LENGTH_SHORT).show()
            }
        }

        @JavascriptInterface
        fun vibrate() {
            runOnUiThread {
                try {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                        val vm = getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager
                        vm.defaultVibrator.vibrate(
                            VibrationEffect.createOneShot(25, VibrationEffect.DEFAULT_AMPLITUDE)
                        )
                    } else {
                        @Suppress("DEPRECATION")
                        val v = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
                        v.vibrate(VibrationEffect.createOneShot(25, VibrationEffect.DEFAULT_AMPLITUDE))
                    }
                } catch (_: Exception) {
                }
            }
        }

        @JavascriptInterface
        fun httpRequest(
            reqId: String,
            method: String,
            urlStr: String,
            headersJson: String,
            body: String,
            timeoutMs: Int
        ) {
            httpExecutor.execute {
                val result = JSONObject()
                var conn: HttpURLConnection? = null
                try {
                    val safeTimeout = timeoutMs.coerceIn(2000, 300000)
                    val url = URL(urlStr)
                    conn = (url.openConnection() as HttpURLConnection).apply {
                        requestMethod = method.uppercase(Locale.ROOT)
                        connectTimeout = safeTimeout.coerceAtMost(15000)
                        readTimeout = safeTimeout
                        useCaches = false
                        instanceFollowRedirects = true
                        setRequestProperty("Accept", "application/json, text/plain, */*")
                    }

                    if (headersJson.isNotBlank()) {
                        val hdrs = JSONObject(headersJson)
                        val keys = hdrs.keys()
                        while (keys.hasNext()) {
                            val k = keys.next()
                            val v = hdrs.optString(k, "")
                            if (v.isNotEmpty()) {
                                conn.setRequestProperty(k, v)
                            }
                        }
                    }

                    val upper = conn.requestMethod
                    if (body.isNotEmpty() && (upper == "POST" || upper == "PUT" || upper == "PATCH")) {
                        conn.doOutput = true
                        OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                            writer.write(body)
                            writer.flush()
                        }
                    }

                    val code = conn.responseCode
                    val stream = if (code in 200..399) conn.inputStream else conn.errorStream
                    val respText = if (stream != null) {
                        BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
                    } else {
                        ""
                    }

                    result.put("ok", code in 200..299)
                    result.put("status", code)
                    result.put("body", respText)
                } catch (e: Exception) {
                    result.put("ok", false)
                    result.put("status", 0)
                    result.put("body", "")
                    result.put("error", e.message ?: e.javaClass.simpleName)
                } finally {
                    conn?.disconnect()
                }

                val quotedId = JSONObject.quote(reqId)
                val quotedPayload = JSONObject.quote(result.toString())
                webView.post {
                    if (!isDestroyed) {
                        webView.evaluateJavascript(
                            "window.__sayanoxHttpCallback && window.__sayanoxHttpCallback($quotedId, $quotedPayload);",
                            null
                        )
                    }
                }
            }
        }

        // ---- Jarvis mode: device actions (app open, intents, accessibility) ----

        private fun jarvisResult(ok: Boolean, message: String = "", extras: JSONObject? = null): String {
            val obj = JSONObject()
            obj.put("ok", ok)
            if (message.isNotEmpty()) obj.put("message", message)
            if (extras != null) {
                val keys = extras.keys()
                while (keys.hasNext()) {
                    val k = keys.next()
                    obj.put(k, extras.get(k))
                }
            }
            return obj.toString()
        }

        private fun launchPackage(pkg: String): Boolean {
            return try {
                val intent = packageManager.getLaunchIntentForPackage(pkg) ?: return false
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                true
            } catch (_: Exception) {
                false
            }
        }

        @JavascriptInterface
        fun openAppByName(name: String): String {
            val query = name.trim().lowercase(Locale.ROOT)
            if (query.isEmpty()) return jarvisResult(false, "No app name given")
            val aliases = mapOf(
                "youtube" to "com.google.android.youtube",
                "yt" to "com.google.android.youtube",
                "whatsapp" to "com.whatsapp",
                "telegram" to "org.telegram.messenger",
                "instagram" to "com.instagram.android",
                "facebook" to "com.facebook.katana",
                "messenger" to "com.facebook.orca",
                "chrome" to "com.android.chrome",
                "gmail" to "com.google.android.gm",
                "maps" to "com.google.android.apps.maps",
                "google maps" to "com.google.android.apps.maps",
                "play store" to "com.android.vending",
                "camera" to "com.android.camera2",
                "settings" to "com.android.settings",
                "termux" to "com.termux",
                "spotify" to "com.spotify.music",
                "brave" to "com.brave.browser",
                "firefox" to "org.mozilla.firefox",
                "calculator" to "com.android.calculator2",
                "alo" to "com.android.calculator2",
                "clock" to "com.google.android.deskclock",
                "photos" to "com.google.android.apps.photos",
                "drive" to "com.google.android.apps.docs",
                "notion" to "notion.id",
                "github" to "com.github.android",
                "twitter" to "com.twitter.android",
                "linkedin" to "com.linkedin.android",
                "netflix" to "com.netflix.mediaclient",
                "zoom" to "us.zoom.videomeetings"
            )
            val aliasPkg = aliases[query]
            if (aliasPkg != null && launchPackage(aliasPkg)) {
                val extra = JSONObject().put("app", name).put("package", aliasPkg)
                Toast.makeText(this@MainActivity, "Opening $name…", Toast.LENGTH_SHORT).show()
                return jarvisResult(true, "Opened $name", extra)
            }
            // Search installed launcher apps by label, then by package name.
            try {
                val mainIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                val resolved = packageManager.queryIntentActivities(mainIntent, 0)
                val apps = resolved.mapNotNull { ri ->
                    val pkg = ri.activityInfo?.packageName ?: return@mapNotNull null
                    val label = ri.loadLabel(packageManager).toString()
                    Triple(label, pkg, ri)
                }.distinctBy { it.second }
                val match = apps.firstOrNull { it.first.equals(name.trim(), ignoreCase = true) }
                    ?: apps.firstOrNull { it.first.lowercase(Locale.ROOT).contains(query) }
                    ?: apps.firstOrNull { it.second.lowercase(Locale.ROOT).contains(query.replace(" ", "")) }
                if (match != null && launchPackage(match.second)) {
                    val extra = JSONObject().put("app", match.first).put("package", match.second)
                    Toast.makeText(this@MainActivity, "Opening ${match.first}…", Toast.LENGTH_SHORT).show()
                    return jarvisResult(true, "Opened ${match.first}", extra)
                }
            } catch (e: Exception) {
                return jarvisResult(false, "Could not open app: ${e.message}")
            }
            if (query == "settings") {
                return openAndroidSetting("settings")
            }
            return jarvisResult(false, "App '$name' not found on this device")
        }

        @JavascriptInterface
        fun getInstalledApps(): String {
            return try {
                val mainIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                val resolved = packageManager.queryIntentActivities(mainIntent, 0)
                val arr = JSONArray()
                val seen = mutableSetOf<String>()
                val items = resolved.mapNotNull { ri ->
                    val pkg = ri.activityInfo?.packageName ?: return@mapNotNull null
                    if (!seen.add(pkg)) return@mapNotNull null
                    val label = ri.loadLabel(packageManager).toString()
                    Pair(label, pkg)
                }.sortedBy { it.first.lowercase(Locale.ROOT) }
                for ((label, pkg) in items.take(400)) {
                    arr.put(JSONObject().put("label", label).put("package", pkg))
                }
                jarvisResult(true, "", JSONObject().put("apps", arr))
            } catch (e: Exception) {
                jarvisResult(false, e.message ?: "Failed to list apps")
            }
        }

        @JavascriptInterface
        fun openUrl(urlStr: String): String {
            val raw = urlStr.trim()
            if (raw.isEmpty()) return jarvisResult(false, "Empty URL")
            val withScheme = if (raw.startsWith("http://") || raw.startsWith("https://")) raw else "https://$raw"
            return try {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(withScheme))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                jarvisResult(true, "Opened $withScheme")
            } catch (e: Exception) {
                jarvisResult(false, "Could not open URL: ${e.message}")
            }
        }

        @JavascriptInterface
        fun dialNumber(number: String): String {
            return try {
                val intent = Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", number.trim(), null))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                jarvisResult(true, "Dialer opened — press call to confirm dialling $number")
            } catch (e: Exception) {
                jarvisResult(false, "Could not open dialer: ${e.message}")
            }
        }

        @JavascriptInterface
        fun openAndroidSetting(screen: String): String {
            val intent = when (screen.trim().lowercase(Locale.ROOT)) {
                "wifi", "wi-fi" -> Intent(Settings.ACTION_WIFI_SETTINGS)
                "bluetooth" -> Intent(Settings.ACTION_BLUETOOTH_SETTINGS)
                "display" -> Intent(Settings.ACTION_DISPLAY_SETTINGS)
                "battery" -> Intent(Intent.ACTION_POWER_USAGE_SUMMARY)
                "apps" -> Intent(Settings.ACTION_APPLICATION_SETTINGS)
                "accessibility" -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                "sound", "volume" -> Intent(Settings.ACTION_SOUND_SETTINGS)
                "security" -> Intent(Settings.ACTION_SECURITY_SETTINGS)
                else -> Intent(Settings.ACTION_SETTINGS)
            }
            return try {
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                jarvisResult(true, "Opened Android Settings")
            } catch (e: Exception) {
                jarvisResult(false, "Could not open settings: ${e.message}")
            }
        }

        @JavascriptInterface
        fun isAccessibilityEnabled(): Boolean {
            if (SayanoxAccessibilityService.instance != null) return true
            return try {
                val enabled = Settings.Secure.getString(
                    contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
                ) ?: ""
                enabled.contains(packageName)
            } catch (_: Exception) {
                false
            }
        }

        @JavascriptInterface
        fun openAccessibilitySettings() {
            runOnUiThread {
                try {
                    startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    Toast.makeText(
                        this@MainActivity,
                        "Enable 'Sayanox Jarvis Control' in Accessibility",
                        Toast.LENGTH_LONG
                    ).show()
                } catch (e: Exception) {
                    Toast.makeText(this@MainActivity, "Could not open Accessibility settings", Toast.LENGTH_SHORT).show()
                }
            }
        }

        private fun accessibilityOffJson(): String =
            jarvisResult(false, "Jarvis Accessibility is OFF. Open Settings → Jarvis → Enable Jarvis Control, then turn on 'Sayanox Jarvis Control' in Android Accessibility settings.")

        @JavascriptInterface
        fun jarvisGlobal(action: String): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            val ok = svc.globalAction(action)
            return jarvisResult(ok, if (ok) "Done: $action" else "Could not do $action")
        }

        @JavascriptInterface
        fun jarvisTapByText(query: String): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            val ok = svc.tapByText(query)
            return jarvisResult(ok, if (ok) "Tapped '$query'" else "On-screen element '$query' not found")
        }

        @JavascriptInterface
        fun jarvisTypeText(text: String): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            val ok = svc.typeText(text)
            return jarvisResult(ok, if (ok) "Typed into the focused field" else "No text field is focused — tap a search/box first, then say 'type ...'")
        }

        @JavascriptInterface
        fun jarvisScroll(direction: String): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            val ok = svc.scroll(direction)
            return jarvisResult(ok, if (ok) "Scrolled $direction" else "Could not scroll")
        }

        @JavascriptInterface
        fun jarvisReadScreen(): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            val texts = svc.visibleTexts()
            val arr = JSONArray()
            for (t in texts) arr.put(t)
            val extra = JSONObject()
                .put("package", svc.currentPackage())
                .put("texts", arr)
                .put("text", texts.joinToString(" · "))
            return jarvisResult(true, "", extra)
        }

        @JavascriptInterface
        fun jarvisScreenshot(): String {
            val svc = SayanoxAccessibilityService.instance ?: return accessibilityOffJson()
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
                return jarvisResult(false, "Screenshot needs Android 11 (API 30) or newer")
            }
            val baseDir = getExternalFilesDir(Environment.DIRECTORY_PICTURES) ?: filesDir
            val dir = File(baseDir, "Sayanox")
            val path = svc.takeScreenshotToFile(dir)
                ?: return jarvisResult(false, "Screenshot failed — Android returned no image")
            Toast.makeText(this@MainActivity, "Screenshot saved", Toast.LENGTH_SHORT).show()
            return jarvisResult(true, "Screenshot saved: $path", JSONObject().put("path", path))
        }

        @JavascriptInterface
        fun goHome(): String {
            return try {
                val intent = Intent(Intent.ACTION_MAIN)
                    .addCategory(Intent.CATEGORY_HOME)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(intent)
                jarvisResult(true, "Went to Home screen")
            } catch (e: Exception) {
                jarvisResult(false, "Could not go Home: ${e.message}")
            }
        }

        @JavascriptInterface
        fun getAppInfo(): String {
            val obj = JSONObject()
            obj.put("platform", "android")
            obj.put("version", BuildConfig.VERSION_NAME)
            obj.put("sdk", Build.VERSION.SDK_INT)
            return obj.toString()
        }
    }
}
