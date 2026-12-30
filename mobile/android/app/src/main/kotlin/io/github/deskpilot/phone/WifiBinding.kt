package io.github.deskpilot.phone

import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Handler
import android.os.Looper

/**
 * Keeps this app on the Wi-Fi.
 *
 * Android sends traffic over mobile data when the Wi-Fi has no internet, and then the computer cannot be
 * reached. Asking for a Wi-Fi with or without internet, and binding the process to it, prevents that.
 */
class WifiBinding(private val connectivity: ConnectivityManager) {
    private val main = Handler(Looper.getMainLooper())
    private var callback: ConnectivityManager.NetworkCallback? = null
    private var bound: Network? = null
    private val waiting = mutableListOf<(Boolean) -> Unit>()

    /** Tells once whether there is a Wi-Fi; without one, after two seconds. A later one is still taken. */
    fun hold(told: (Boolean) -> Unit) {
        if (bound != null) return told(true)
        waiting += told
        main.postDelayed({ answer(bound != null) }, PATIENCE_MS)
        if (callback != null) return
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        val listener = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) = onMain(this) {
                if (connectivity.bindProcessToNetwork(network)) bound = network
                answer(bound != null)
            }

            override fun onLost(network: Network) = onMain(this) {
                if (network == bound) unbind()
            }
        }
        callback = listener
        try {
            connectivity.requestNetwork(request, listener)
        } catch (_: RuntimeException) { // no permission, or too many requests
            callback = null
            answer(false)
        }
    }

    fun release() {
        callback?.let(connectivity::unregisterNetworkCallback)
        callback = null
        unbind()
        answer(false)
    }

    private fun onMain(listener: ConnectivityManager.NetworkCallback, work: () -> Unit) {
        main.post { if (callback === listener) work() }
    }

    private fun unbind() {
        if (bound != null) connectivity.bindProcessToNetwork(null)
        bound = null
    }

    private fun answer(found: Boolean) {
        val all = waiting.toList()
        waiting.clear()
        all.forEach { it(found) }
    }

    private companion object {
        const val PATIENCE_MS = 2000L
    }
}
