package com.sayanox.agent

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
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
import org.json.JSONObject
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
