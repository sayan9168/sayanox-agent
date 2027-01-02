package com.sayanox.agent

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Bitmap
import android.hardware.HardwareBuffer
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.io.File
import java.io.FileOutputStream
import java.util.ArrayDeque
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Sayanox Jarvis control service.
 *
 * When the user enables this service in Android Settings > Accessibility,
 * Sayanox Agent (Jarvis mode) can read the visible screen text and perform
 * taps, text entry, scrolling and system navigation on the user's behalf —
 * always initiated from an explicit user command in the app.
 */
class SayanoxAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: SayanoxAccessibilityService? = null
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onUnbind(intent: Intent?): Boolean {
        if (instance === this) {
            instance = null
        }
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Intentionally unused: actions are driven on-demand from the JS bridge.
    }

    override fun onInterrupt() {
        // No-op
    }

    fun globalAction(name: String): Boolean {
        val action = when (name.lowercase(Locale.ROOT).trim()) {
            "home" -> GLOBAL_ACTION_HOME
            "back" -> GLOBAL_ACTION_BACK
            "recents", "recent" -> GLOBAL_ACTION_RECENTS
            "notifications", "notification" -> GLOBAL_ACTION_NOTIFICATIONS
            "quick_settings", "quicksettings" -> GLOBAL_ACTION_QUICK_SETTINGS
            "power_dialog", "power" -> GLOBAL_ACTION_POWER_DIALOG
            "lock" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) GLOBAL_ACTION_LOCK_SCREEN else -1
            else -> -1
        }
        if (action == -1) return false
        return performGlobalAction(action)
    }

    fun currentPackage(): String {
        return try {
            rootInActiveWindow?.packageName?.toString().orEmpty()
        } catch (_: Exception) {
            ""
        }
    }

    /** Visible text / content-description labels on the current screen (for "read screen"). */
    fun visibleTexts(limit: Int = 80): List<String> {
        val root = rootInActiveWindow ?: return emptyList()
        val out = mutableListOf<String>()
        val seen = mutableSetOf<String>()
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var visited = 0
        while (!queue.isEmpty() && out.size < limit && visited < 800) {
            val node = queue.poll() ?: break
            visited++
            val label = (node.text?.toString()?.trim().orEmpty())
                .ifEmpty { node.contentDescription?.toString()?.trim().orEmpty() }
            if (label.isNotEmpty() && seen.add(label)) {
                out.add(label.take(160))
            }
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { queue.add(it) }
            }
        }
        return out
    }

    /** Tap the first visible element whose text/content-description matches [query]. */
    fun tapByText(query: String): Boolean {
        val node = findByLabel(query) ?: return false
        return clickNode(node)
    }

    /** Type [text] into the currently focused editable field (or first editable found). */
    fun typeText(text: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val target = try {
            findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        } catch (_: Exception) {
            null
        } ?: findEditable(root) ?: return false
        val args = Bundle()
        args.putCharSequence(
            AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
            text
        )
        return target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
    }

    /** Scroll the first scrollable container forward ("down") or backward ("up"). */
    fun scroll(direction: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val node = findScrollable(root) ?: run {
            // Fall back to a physical swipe gesture.
            return swipe(direction)
        }
        val act = if (direction.lowercase(Locale.ROOT).contains("up")) {
            AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        } else {
            AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
        }
        return node.performAction(act)
    }

    /** Physical swipe gesture (finger movement) across the centre of the screen. */
    fun swipe(direction: String): Boolean {
        val metrics = resources.displayMetrics
        val cx = metrics.widthPixels / 2f
        val upper = metrics.heightPixels * 0.30f
        val lower = metrics.heightPixels * 0.75f
        val path = Path()
        if (direction.lowercase(Locale.ROOT).contains("up")) {
            path.moveTo(cx, lower)
            path.lineTo(cx, upper)
        } else {
            path.moveTo(cx, upper)
            path.lineTo(cx, lower)
        }
        return dispatchPath(path, 450)
    }

    fun tapAt(x: Float, y: Float): Boolean {
        val path = Path()
        path.moveTo(x, y)
        path.lineTo(x + 1f, y + 1f)
        return dispatchPath(path, 60)
    }

    /**
     * Capture the current screen to a PNG file in [dir]. Returns the file path,
     * or null on failure / Android < 11 (API 30).
     */
    fun takeScreenshotToFile(dir: File): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return null
        val latch = CountDownLatch(1)
        var savedPath: String? = null

        fun handleScreenshotBuffer(screenshotBuffer: HardwareBuffer) {
            try {
                dir.mkdirs()
                val file = File(dir, "screenshot_" + System.currentTimeMillis() + ".png")
                val bitmap = Bitmap.wrapHardwareBuffer(screenshotBuffer, null)
                if (bitmap != null) {
                    FileOutputStream(file).use { out ->
                        bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
                    }
                    savedPath = file.absolutePath
                    bitmap.recycle()
                }
                screenshotBuffer.close()
            } catch (_: Exception) {
            }
            latch.countDown()
        }

        try {
            takeScreenshot(
                Display.DEFAULT_DISPLAY,
                mainExecutor,
                object : AccessibilityService.TakeScreenshotCallback {
                    // API 34+ framework callback (compileSdk 34 signature).
                    override fun onSuccess(result: AccessibilityService.ScreenshotResult) {
                        val buffer = result.hardwareBuffer
                        if (buffer != null) {
                            handleScreenshotBuffer(buffer)
                        } else {
                            latch.countDown()
                        }
                    }

                    // Android 11–13 (API 30–33) runtime callback: the framework
                    // interface there declares onSuccess(HardwareBuffer). This
                    // plain method has the exact JVM signature, so it satisfies
                    // the older interface at runtime (not an override on API 34).
                    fun onSuccess(screenshotBuffer: HardwareBuffer) {
                        handleScreenshotBuffer(screenshotBuffer)
                    }

                    override fun onFailure(errorCode: Int) {
                        latch.countDown()
                    }
                }
            )
        } catch (_: Exception) {
            return null
        }
        latch.await(6, TimeUnit.SECONDS)
        return savedPath
    }

    private fun dispatchPath(path: Path, durationMs: Long): Boolean {
        val stroke = GestureDescription.StrokeDescription(path, 0, durationMs)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        return try {
            dispatchGesture(
                gesture,
                object : AccessibilityService.GestureResultCallback() {
                    override fun onCompleted(gestureDescription: GestureDescription?) {
                        super.onCompleted(gestureDescription)
                    }

                    override fun onCancelled(gestureDescription: GestureDescription?) {
                        super.onCancelled(gestureDescription)
                    }
                },
                null
            )
        } catch (_: Exception) {
            false
        }
    }

    private fun clickNode(start: AccessibilityNodeInfo): Boolean {
        var node: AccessibilityNodeInfo? = start
        var depth = 0
        while (node != null && depth < 8) {
            if (node.isClickable && node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                return true
            }
            node = node.parent
            depth++
        }
        // Last resort: gesture-tap the matched node's centre.
        val bounds = Rect()
        start.getBoundsInScreen(bounds)
        if (bounds.width() > 0 && bounds.height() > 0) {
            return tapAt(bounds.exactCenterX(), bounds.exactCenterY())
        }
        return false
    }

    private fun findByLabel(query: String): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        val q = query.trim().lowercase(Locale.ROOT)
        if (q.isEmpty()) return null
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var containsMatch: AccessibilityNodeInfo? = null
        var visited = 0
        while (!queue.isEmpty() && visited < 800) {
            val node = queue.poll() ?: break
            visited++
            val text = node.text?.toString()?.trim().orEmpty().lowercase(Locale.ROOT)
            val desc = node.contentDescription?.toString()?.trim().orEmpty().lowercase(Locale.ROOT)
            if (text == q || desc == q) {
                return node
            }
            if (containsMatch == null && ((q.length >= 2 && text.contains(q)) || (q.length >= 2 && desc.contains(q)))) {
                containsMatch = node
            }
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { queue.add(it) }
            }
        }
        return containsMatch
    }

    private fun findEditable(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var visited = 0
        while (!queue.isEmpty() && visited < 800) {
            val node = queue.poll() ?: break
            visited++
            if (node.isEditable) return node
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { queue.add(it) }
            }
        }
        return null
    }

    private fun findScrollable(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var visited = 0
        while (!queue.isEmpty() && visited < 800) {
            val node = queue.poll() ?: break
            visited++
            if (node.isScrollable) return node
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { queue.add(it) }
            }
        }
        return null
    }
}
