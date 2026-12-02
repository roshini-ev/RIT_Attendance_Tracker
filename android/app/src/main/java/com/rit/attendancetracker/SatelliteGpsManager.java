package com.rit.attendancetracker;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

/**
 * Acquires a fresh satellite GPS fix exclusively from {@link LocationManager#GPS_PROVIDER}.
 * Never uses cached getLastKnownLocation(), network/Wi-Fi providers, barometer, or elevation APIs.
 */
public class SatelliteGpsManager {

    public static final long FIX_TIMEOUT_MS = 25000L;

    public interface Callback {
        void onFixAcquired(
                double latitude,
                double longitude,
                double altitudeMeters,
                @Nullable Float verticalAccuracyMeters);

        void onError(@NonNull String errorCode, @NonNull String message);
    }

    private final Context appContext;
    private final LocationManager locationManager;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private LocationListener activeListener;
    private Runnable timeoutRunnable;
    private Callback activeCallback;
    private long requestStartTimeMs = 0L;
    private boolean waitingForFix = false;

    public SatelliteGpsManager(@NonNull Context context) {
        this.appContext = context.getApplicationContext();
        this.locationManager = (LocationManager) appContext.getSystemService(Context.LOCATION_SERVICE);
    }

    public boolean hasFineLocationPermission() {
        return ContextCompat.checkSelfPermission(appContext, Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    public boolean isGpsEnabled() {
        if (locationManager == null) {
            return false;
        }
        try {
            return locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER);
        } catch (Exception e) {
            return false;
        }
    }

    @SuppressLint("MissingPermission")
    public void requestFreshFix(@NonNull Callback callback) {
        stop();

        if (!hasFineLocationPermission()) {
            callback.onError("PERMISSION_DENIED", "Location permission is required to read satellite GPS altitude.");
            return;
        }

        if (locationManager == null || !isGpsEnabled()) {
            callback.onError("GPS_DISABLED", "GPS is disabled. Please enable Location Services (GPS) and try again.");
            return;
        }

        activeCallback = callback;
        requestStartTimeMs = System.currentTimeMillis();
        waitingForFix = true;

        activeListener = new LocationListener() {
            @Override
            public void onLocationChanged(@NonNull Location location) {
                if (!waitingForFix) {
                    return;
                }
                if (!LocationManager.GPS_PROVIDER.equals(location.getProvider())) {
                    return;
                }
                // Reject stale cached fixes predating this request
                if (location.getTime() > 0 && location.getTime() < (requestStartTimeMs - 2000L)) {
                    return;
                }
                // Require satellite-derived altitude on the fix
                if (!location.hasAltitude()) {
                    return;
                }

                double lat = location.getLatitude();
                double lon = location.getLongitude();
                double alt = location.getAltitude();
                Float vAcc = null;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && location.hasVerticalAccuracy()) {
                    vAcc = location.getVerticalAccuracyMeters();
                }

                Callback cb = activeCallback;
                stop();
                if (cb != null) {
                    cb.onFixAcquired(lat, lon, alt, vAcc);
                }
            }

            @Override
            public void onProviderDisabled(@NonNull String provider) {
                if (LocationManager.GPS_PROVIDER.equals(provider) && waitingForFix) {
                    Callback cb = activeCallback;
                    stop();
                    if (cb != null) {
                        cb.onError("GPS_DISABLED", "GPS was turned off. Please enable Location Services and try again.");
                    }
                }
            }

            @Override
            public void onProviderEnabled(@NonNull String provider) {
                // No-op
            }

            @Override
            @Deprecated
            public void onStatusChanged(String provider, int status, Bundle extras) {
                // Required for older Android API compatibility
            }
        };

        timeoutRunnable = () -> {
            if (!waitingForFix) {
                return;
            }
            Callback cb = activeCallback;
            stop();
            if (cb != null) {
                cb.onError(
                        "GPS_TIMEOUT",
                        "Satellite GPS fix unavailable. Please move to an open area or near a window and try again.");
            }
        };

        mainHandler.postDelayed(timeoutRunnable, FIX_TIMEOUT_MS);

        try {
            locationManager.requestLocationUpdates(
                    LocationManager.GPS_PROVIDER,
                    0L,
                    0f,
                    activeListener,
                    Looper.getMainLooper());
        } catch (Exception e) {
            Callback cb = activeCallback;
            stop();
            if (cb != null) {
                cb.onError("GPS_ERROR", "Unable to start satellite GPS: " + e.getMessage());
            }
        }
    }

    public void stop() {
        waitingForFix = false;
        if (timeoutRunnable != null) {
            mainHandler.removeCallbacks(timeoutRunnable);
            timeoutRunnable = null;
        }
        if (activeListener != null && locationManager != null) {
            try {
                locationManager.removeUpdates(activeListener);
            } catch (Exception ignored) {
            }
            activeListener = null;
        }
        activeCallback = null;
    }
}
