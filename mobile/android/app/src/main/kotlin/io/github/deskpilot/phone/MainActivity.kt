package io.github.deskpilot.phone

import android.content.Intent
import android.net.ConnectivityManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val wifi by lazy { WifiBinding(getSystemService(ConnectivityManager::class.java)) }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "deskpilot/phone").setMethodCallHandler { call, result ->
            when (call.method) {
                "holdWifi" -> wifi.hold(result::success)
                "releaseWifi" -> {
                    wifi.release()
                    result.success(null)
                }
                "keepScreenOn" -> {
                    val flag = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                    if (call.arguments == true) window.addFlags(flag) else window.clearFlags(flag)
                    result.success(null)
                }
                "openSettings" -> {
                    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
                    result.success(null)
                }
                "forgetPhotos" -> {
                    cacheDir.listFiles()?.forEach { it.deleteRecursively() }
                    result.success(null)
                }
                "name" -> result.success(Build.MODEL)
                else -> result.notImplemented()
            }
        }
    }

    override fun onDestroy() {
        wifi.release()
        super.onDestroy()
    }
}
