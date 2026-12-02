import { useState, useEffect, useRef, type FormEvent } from 'react';

declare global {
  interface Window {
    AndroidBridge?: {
      onLoginPageLoaded: () => void;
      onStaffPageLoaded: (staffId: string, alreadyPushed: boolean) => void;
      onStaffLoggedOut: () => void;
      requestPhoneNumberHint: () => void;
      getSelectedPhoneNumber: () => string;
      requestSatelliteGpsFix?: () => void;
      cancelSatelliteGpsFix?: () => void;
      openLocationSettings?: () => void;
    };
    onNativePhoneSelected?: (phone: string) => void;
    onNativePhoneCleared?: () => void;
    onNativePhoneCancelled?: () => void;
    onNativeSatelliteGpsSuccess?: (fix: {
      latitude: number;
      longitude: number;
      altitude: number;
      verticalAccuracyMeters?: number | null;
      provider?: string;
      altitudeReference?: string;
    }) => void;
    onNativeSatelliteGpsError?: (code: string, message: string) => void;
  }
}

// Demo credentials
const DUMMY_STAFF: Record<string, string> = {
  ADMIN01: 'admin123',
  HOD01: 'staff123',
};

for (let i = 1; i <= 50; i++) {
  const id = `STAFF${i.toString().padStart(3, '0')}`;
  DUMMY_STAFF[id] = 'staff123';
}

function isValidStaff(id: string, pass: string): boolean {
  const nid = id.trim().toUpperCase();
  const p = pass.trim();
  if (DUMMY_STAFF[nid] && DUMMY_STAFF[nid] === p) return true;
  if (/^STAFF\d+$/i.test(nid) && p === 'staff123') return true;
  return false;
}

export default function App() {
  const isAndroid = typeof window !== 'undefined' && Boolean(window.AndroidBridge);

  const [staffId, setStaffId] = useState<string | null>(() => {
    return sessionStorage.getItem('rit_staff_id');
  });
  const [inputStaffId, setInputStaffId] = useState('STAFF001');
  const [inputPassword, setInputPassword] = useState('staff123');
  const [loginError, setLoginError] = useState<string | null>(null);

  const [hasPushed, setHasPushed] = useState<boolean>(false);
  const [isPushing, setIsPushing] = useState<boolean>(false);
  const [pushStepStatus, setPushStepStatus] = useState<string | null>(null);
  const [pushSuccessDetails, setPushSuccessDetails] = useState<{
    staffId: string;
    block: string;
    floor: string;
    altitude: number | null;
    timestamp: string;
  } | null>(null);
  const [remarkText, setRemarkText] = useState<string>('');
  const [isSubmittingRemark, setIsSubmittingRemark] = useState<boolean>(false);
  const [remarkStatus, setRemarkStatus] = useState<{ message: string; isError: boolean } | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [selectedPhone, setSelectedPhone] = useState<string | null>(() => {
    if (typeof window !== 'undefined' && window.AndroidBridge) {
      try {
        const val = window.AndroidBridge.getSelectedPhoneNumber();
        return val && val.trim() ? val.trim() : null;
      } catch {
        return null;
      }
    }
    return null;
  });

  const justLoggedInRef = useRef<boolean>(false);

  // Register native Android callbacks
  useEffect(() => {
    window.onNativePhoneSelected = (phone: string) => {
      const clean = phone ? phone.trim() : '';
      setSelectedPhone(clean.length > 0 ? clean : null);
      if (clean.length > 0) {
        setErrorMessage(null);
      }
    };
    window.onNativePhoneCleared = () => {
      setSelectedPhone(null);
    };
    window.onNativePhoneCancelled = () => {
      setSelectedPhone(null);
      setErrorMessage('Phone number selection is required before pushing attendance.');
    };

    return () => {
      delete window.onNativePhoneSelected;
      delete window.onNativePhoneCleared;
      delete window.onNativePhoneCancelled;
    };
  }, []);

  const handleLogout = () => {
    sessionStorage.removeItem('rit_staff_id');
    setStaffId(null);
    setHasPushed(false);
    setIsPushing(false);
    setPushStepStatus(null);
    setPushSuccessDetails(null);
    setRemarkText('');
    setIsSubmittingRemark(false);
    setRemarkStatus(null);
    setErrorMessage(null);
    setSelectedPhone(null);
    justLoggedInRef.current = false;

    fetch('/logout', { credentials: 'same-origin' }).catch(() => {});
    if (isAndroid && window.AndroidBridge) {
      try {
        window.AndroidBridge.onStaffLoggedOut();
      } catch {
        // ignore
      }
    }
  };

  // Notify Android login state & verify status when staffId changes or loads
  useEffect(() => {
    if (!staffId) {
      setHasPushed(false);
      setSelectedPhone(null);
      if (isAndroid && window.AndroidBridge) {
        try {
          window.AndroidBridge.onLoginPageLoaded();
        } catch {
          // ignore
        }
      }
      return;
    }

    if (justLoggedInRef.current) {
      justLoggedInRef.current = false;
      return;
    }

    setHasPushed(false);
    fetch(`/api/status?staffId=${encodeURIComponent(staffId)}`, {
      credentials: 'same-origin',
    })
      .then((res) => res.json())
      .then((data) => {
        const pushed = Boolean(data && data.pushed);
        setHasPushed(pushed);
        if (isAndroid && window.AndroidBridge) {
          try {
            const existing = window.AndroidBridge.getSelectedPhoneNumber();
            setSelectedPhone(existing && existing.trim() ? existing.trim() : null);
            window.AndroidBridge.onStaffPageLoaded(staffId, pushed);
          } catch {
            // ignore
          }
        }
      })
      .catch(() => {
        const today = new Date().toISOString().slice(0, 10);
        const localRecorded = localStorage.getItem(`pushed_${staffId}`);
        const pushed = localRecorded === today;
        setHasPushed(pushed);
        if (isAndroid && window.AndroidBridge) {
          try {
            const existing = window.AndroidBridge.getSelectedPhoneNumber();
            setSelectedPhone(existing && existing.trim() ? existing.trim() : null);
            window.AndroidBridge.onStaffPageLoaded(staffId, pushed);
          } catch {
            // ignore
          }
        }
      });
  }, [staffId, isAndroid]);

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    setLoginError(null);
    setErrorMessage(null);

    const normalizedId = inputStaffId.trim().toUpperCase();
    const password = inputPassword.trim();

    try {
      const response = await fetch('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ staffId: normalizedId, password }),
      });

      const data = await response.json();

      if (response.ok && data.success) {
        const alreadyPushed = Boolean(data.alreadyPushed);
        sessionStorage.setItem('rit_staff_id', normalizedId);
        justLoggedInRef.current = true;
        setHasPushed(alreadyPushed);
        setStaffId(normalizedId);

        if (isAndroid && window.AndroidBridge) {
          try {
            const existing = window.AndroidBridge.getSelectedPhoneNumber();
            setSelectedPhone(existing && existing.trim() ? existing.trim() : null);
            window.AndroidBridge.onStaffPageLoaded(normalizedId, alreadyPushed);
          } catch {
            // ignore
          }
        }
      } else {
        setLoginError(data.message || 'Invalid Staff ID or Password');
      }
    } catch {
      if (isValidStaff(normalizedId, password)) {
        const today = new Date().toISOString().slice(0, 10);
        const pushed = localStorage.getItem(`pushed_${normalizedId}`) === today;
        sessionStorage.setItem('rit_staff_id', normalizedId);
        justLoggedInRef.current = true;
        setHasPushed(pushed);
        setStaffId(normalizedId);

        if (isAndroid && window.AndroidBridge) {
          try {
            window.AndroidBridge.onStaffPageLoaded(normalizedId, pushed);
          } catch {
            // ignore
          }
        }
      } else {
        setLoginError('Invalid Staff ID or Password');
      }
    }
  };

  const processAttendanceWithFix = async (
    latitude: number,
    longitude: number,
    altitude: number | null,
    verticalAccuracyMeters: number | null,
    phoneToSubmit: string
  ) => {
    if (!staffId) return;

    try {
      // Step 2: Identify block using existing geofencing
      setPushStepStatus('Detecting block...');
      let detectedBlock = 'Outside';
      try {
        const blockRes = await fetch('/api/detect-block', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify({ latitude, longitude }),
        });
        if (!blockRes.ok) {
          throw new Error('Block detection failed.');
        }
        const blockData = await blockRes.json();
        detectedBlock = blockData.block || 'Outside';

        // Step 3/4/5: Detect floor from central block-wise configuration if inside a valid block
        if (detectedBlock !== 'Outside') {
          setPushStepStatus('Detecting floor...');
        }
      } catch {
        setIsPushing(false);
        setPushStepStatus(null);
        setErrorMessage('Backend unavailable. Could not detect block.');
        return;
      }

      // Step 6: Register attendance (backend verifies block, floor, and updates Excel + Google Sheets)
      setPushStepStatus('Registering attendance...');
      const response = await fetch('/api/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({
          staffId,
          latitude,
          longitude,
          altitude,
          verticalAccuracyMeters,
          phoneNumber: phoneToSubmit,
          androidApp: isAndroid,
        }),
      });

      const data = await response.json();

      if (response.ok && data.success) {
        setHasPushed(true);
        setIsPushing(false);
        setPushStepStatus(null);
        const today = new Date().toISOString().slice(0, 10);
        localStorage.setItem(`pushed_${staffId}`, today);
        setErrorMessage(null);
        setPushSuccessDetails({
          staffId: data.staff_id || staffId,
          block: data.block || detectedBlock,
          floor: data.floor_number || 'Unknown',
          altitude: typeof data.altitude === 'number' ? data.altitude : altitude,
          timestamp: data.time || new Date().toLocaleTimeString(),
        });
      } else {
        setIsPushing(false);
        setPushStepStatus(null);
        if (data.alreadyPushed) {
          setHasPushed(true);
        }
        setErrorMessage(data.message || data.error || 'Failed to record attendance.');
      }
    } catch {
      setIsPushing(false);
      setPushStepStatus(null);
      setErrorMessage('Backend unavailable. Please try again.');
    }
  };

  const handlePush = () => {
    if (hasPushed || isPushing || !staffId) return;

    let phoneToSubmit = 'Unavailable';
    if (isAndroid) {
      let nativePhone = '';
      try {
        nativePhone = window.AndroidBridge?.getSelectedPhoneNumber() || '';
      } catch {
        nativePhone = '';
      }
      if (!nativePhone.trim()) {
        setSelectedPhone(null);
        setErrorMessage('Please select your phone number (or Unavailable) before pushing.');
        return;
      }
      phoneToSubmit = nativePhone.trim();
      setSelectedPhone(phoneToSubmit);
    }

    setErrorMessage(null);
    setPushSuccessDetails(null);
    setIsPushing(true);

    // Prefer native Android GPS_PROVIDER satellite acquisition when running in the Android APK
    if (isAndroid && window.AndroidBridge?.requestSatelliteGpsFix) {
      setPushStepStatus('Reading satellite GPS altitude...');
      window.onNativeSatelliteGpsSuccess = (fix) => {
        delete window.onNativeSatelliteGpsSuccess;
        delete window.onNativeSatelliteGpsError;
        processAttendanceWithFix(
          fix.latitude,
          fix.longitude,
          typeof fix.altitude === 'number' ? fix.altitude : null,
          typeof fix.verticalAccuracyMeters === 'number' ? fix.verticalAccuracyMeters : null,
          phoneToSubmit
        );
      };
      window.onNativeSatelliteGpsError = (_code, message) => {
        delete window.onNativeSatelliteGpsSuccess;
        delete window.onNativeSatelliteGpsError;
        setIsPushing(false);
        setPushStepStatus(null);
        setErrorMessage(message || 'Unable to acquire satellite GPS fix.');
      };
      try {
        window.AndroidBridge.requestSatelliteGpsFix();
      } catch {
        delete window.onNativeSatelliteGpsSuccess;
        delete window.onNativeSatelliteGpsError;
        setIsPushing(false);
        setPushStepStatus(null);
        setErrorMessage('Unable to start satellite GPS acquisition.');
      }
      return;
    }

    if (!navigator.geolocation) {
      setIsPushing(false);
      setErrorMessage('Unable to determine your location. Please try again.');
      return;
    }

    setPushStepStatus('Reading satellite GPS altitude...');
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const latitude = position.coords.latitude;
        const longitude = position.coords.longitude;
        const altitude = typeof position.coords.altitude === 'number' ? position.coords.altitude : null;
        processAttendanceWithFix(latitude, longitude, altitude, null, phoneToSubmit);
      },
      (geoError) => {
        setIsPushing(false);
        setPushStepStatus(null);
        if (geoError.code === geoError.PERMISSION_DENIED) {
          setErrorMessage('Location required');
        } else {
          setErrorMessage('Unable to determine your location. Please try again.');
        }
      },
      {
        enableHighAccuracy: true,
        timeout: 20000,
        maximumAge: 0,
      }
    );
  };

  const handleRemarkSubmit = async () => {
    const targetStaffId = (staffId || sessionStorage.getItem('rit_staff_id') || '').trim().toUpperCase();
    const trimmed = remarkText.trim();

    if (!targetStaffId) {
      setRemarkStatus({ message: 'Staff ID not detected. Please log in again.', isError: true });
      return;
    }

    if (!trimmed) {
      setRemarkStatus({ message: 'Please enter a remark before submitting.', isError: true });
      return;
    }

    if (trimmed.length > 50) {
      setRemarkStatus({ message: 'Remark cannot exceed 50 characters.', isError: true });
      return;
    }

    setIsSubmittingRemark(true);
    setRemarkStatus(null);

    try {
      const response = await fetch('/api/remark', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({
          staff_id: targetStaffId,
          remark: trimmed,
        }),
      });

      const data = await response.json();
      if (response.ok && data.success) {
        setRemarkText('');
        setRemarkStatus({ message: 'Remark submitted successfully!', isError: false });
      } else {
        setRemarkStatus({
          message: data.error || data.message || 'Failed to submit remark.',
          isError: true,
        });
      }
    } catch {
      setRemarkStatus({ message: 'Network error. Please try again.', isError: true });
    } finally {
      setIsSubmittingRemark(false);
    }
  };

  const handleRequestPhoneHint = () => {
    setErrorMessage(null);
    if (isAndroid && window.AndroidBridge) {
      try {
        window.AndroidBridge.requestPhoneNumberHint();
      } catch {
        setErrorMessage('Unable to launch phone number selector.');
      }
    }
  };

  // ----------------------------------------------------
  // VIEW 1: Login Page
  // ----------------------------------------------------
  if (!staffId) {
    return (
      <div
        id="loginPage"
        className="min-h-screen w-full flex items-center justify-center bg-slate-100 p-4"
      >
        <div
          id="loginCard"
          className="w-full max-w-sm bg-white rounded-xl border border-slate-200 shadow-sm p-8"
        >
          <div className="text-center mb-6">
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">Staff Attendance</h1>
            <p className="text-xs font-medium text-slate-500 mt-1">Rajalakshmi Institute of Technology</p>
          </div>

          {loginError && (
            <div
              id="loginErrorBanner"
              className="mb-4 p-2.5 bg-red-50 border border-red-200 text-red-700 text-xs font-medium rounded-lg text-center"
            >
              {loginError}
            </div>
          )}

          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label
                htmlFor="staffIdInput"
                className="block text-xs font-semibold text-slate-700 mb-1"
              >
                Staff ID
              </label>
              <input
                id="staffIdInput"
                type="text"
                value={inputStaffId}
                onChange={(e) => setInputStaffId(e.target.value)}
                placeholder="e.g. STAFF001"
                required
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-sky-500"
              />
            </div>

            <div>
              <label
                htmlFor="passwordInput"
                className="block text-xs font-semibold text-slate-700 mb-1"
              >
                Password
              </label>
              <input
                id="passwordInput"
                type="password"
                value={inputPassword}
                onChange={(e) => setInputPassword(e.target.value)}
                placeholder="••••••••"
                required
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-sky-500"
              />
            </div>

            <button
              id="loginSubmitButton"
              type="submit"
              className="w-full py-2.5 bg-sky-600 hover:bg-sky-700 active:bg-sky-800 text-white text-sm font-semibold rounded-lg transition-colors cursor-pointer"
            >
              Login
            </button>
          </form>

          <div
            id="demoCredentialsInfo"
            className="mt-6 p-3 bg-slate-50 border border-dashed border-slate-300 rounded-lg text-center"
          >
            <span className="inline-block text-[10px] font-bold text-sky-700 tracking-wider mb-1">
              PORTAL ACCESS CREDENTIALS
            </span>
            <p className="text-xs text-slate-700 font-mono">
              Staff IDs: <strong className="text-slate-900">STAFF001</strong> to <strong className="text-slate-900">STAFF050</strong> (or any <span className="text-sky-700">STAFF###</span>)
            </p>
            <p className="text-xs text-slate-600 font-mono mt-0.5">
              Default Password: <strong className="text-slate-900">staff123</strong>
            </p>
          </div>
        </div>
      </div>
    );
  }

  // ----------------------------------------------------
  // VIEW 2: Staff Screen
  // ----------------------------------------------------
  const pushDisabled = hasPushed || isPushing || (isAndroid && !selectedPhone);

  return (
    <div
      id="staffScreenContainer"
      className="relative min-h-screen w-full flex flex-col items-center justify-center bg-white px-4 py-8 select-none overflow-y-auto"
    >
      <div className="absolute top-4 right-4">
        <button
          onClick={handleLogout}
          className="text-xs font-medium text-slate-400 hover:text-slate-700 px-3 py-1.5 rounded-lg border border-slate-200 hover:border-slate-300 bg-white transition-colors cursor-pointer"
        >
          Logout / Switch ID
        </button>
      </div>

      <div
        id="staffCenterWrapper"
        className="flex flex-col items-center justify-center text-center w-full max-w-xs"
      >
        <div
          id="staffIdDisplay"
          className="text-3xl font-bold tracking-wider text-slate-800 mb-2"
        >
          {staffId}
        </div>

        {isAndroid && (
          <div className="mb-3 flex flex-col items-center gap-1.5">
            <div
              className={`px-3 py-1 rounded-full text-xs font-semibold ${
                selectedPhone === 'Unavailable'
                  ? 'bg-amber-100 text-amber-800'
                  : selectedPhone
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-red-100 text-red-800'
              }`}
            >
              📱 Phone: {selectedPhone || 'Selection Required'}
            </div>
            {!selectedPhone && !hasPushed && (
              <button
                type="button"
                onClick={handleRequestPhoneHint}
                className="px-3.5 py-1 bg-amber-500 hover:bg-amber-600 text-white text-xs font-bold rounded-lg shadow-sm cursor-pointer"
              >
                Select Phone Number
              </button>
            )}
          </div>
        )}

        <button
          id="pushButton"
          disabled={pushDisabled}
          onClick={handlePush}
          className={`w-56 h-14 text-xl font-bold tracking-widest rounded-xl transition-all duration-200 flex items-center justify-center ${
            hasPushed || (isAndroid && !selectedPhone)
              ? 'bg-slate-400 text-slate-100 cursor-not-allowed shadow-none'
              : isPushing
              ? 'bg-sky-500 text-white cursor-wait opacity-90'
              : 'bg-sky-600 text-white hover:bg-sky-700 active:translate-y-0.5 shadow-md shadow-sky-600/25 cursor-pointer'
          }`}
        >
          {hasPushed ? 'PUSHED' : isPushing ? '...' : 'PUSH'}
        </button>

        {/* Processing step status or error notification */}
        {pushStepStatus && (
          <div
            id="pushStepStatus"
            className="mt-2 text-xs font-semibold text-sky-700 min-h-4 max-w-xs"
          >
            {pushStepStatus}
          </div>
        )}

        <div
          id="errorMessage"
          className="mt-1.5 text-xs font-medium text-red-500 min-h-4 max-w-xs"
        >
          {errorMessage || ''}
        </div>

        {pushSuccessDetails && (
          <div
            id="pushSuccessCard"
            className="mt-2 w-full p-2.5 bg-emerald-50 border border-emerald-200 rounded-lg text-left text-xs text-emerald-900 space-y-0.5"
          >
            <div className="font-bold text-emerald-800 text-center mb-1">
              ATTENDANCE REGISTERED SUCCESSFULLY
            </div>
            <div><strong>Staff ID:</strong> {pushSuccessDetails.staffId}</div>
            <div><strong>Block:</strong> {pushSuccessDetails.block}</div>
            <div>
              <strong>Floor:</strong>{' '}
              <span className={pushSuccessDetails.floor === 'Unknown' ? 'text-amber-700 font-bold' : ''}>
                {pushSuccessDetails.floor}
              </span>
            </div>
            <div>
              <strong>GPS Altitude:</strong>{' '}
              {pushSuccessDetails.altitude !== null ? `${pushSuccessDetails.altitude.toFixed(2)} m` : 'Unavailable'}
            </div>
            <div><strong>Timestamp:</strong> {pushSuccessDetails.timestamp}</div>
          </div>
        )}

        {/* Staff Remarks Section DIRECTLY BELOW PUSH Button */}
        <div id="staffRemarksSection" className="w-full mt-2.5 flex flex-col text-left">
          <div className="w-full border-t border-slate-200 mb-2" />

          <div className="flex items-center justify-between mb-1.5">
            <h3 className="text-xs font-bold text-slate-700 uppercase tracking-wider">
              Staff Remarks
            </h3>
            <span
              id="remarkCharCount"
              className={`text-[11px] font-mono ${remarkText.length > 50 ? 'text-red-500 font-bold' : 'text-slate-400'}`}
            >
              {remarkText.length}/50
            </span>
          </div>

          <textarea
            id="remarkContent"
            name="remark"
            rows={2}
            maxLength={50}
            value={remarkText}
            onChange={(e) => {
              if (e.target.value.length <= 50) {
                setRemarkText(e.target.value);
              }
              if (remarkStatus) setRemarkStatus(null);
            }}
            placeholder="Enter your remark..."
            className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-sky-500 bg-slate-50 resize-none text-slate-800 placeholder:text-slate-400 leading-snug"
          />

          <button
            type="button"
            id="btnSubmitRemark"
            disabled={isSubmittingRemark}
            onClick={handleRemarkSubmit}
            className="w-full h-10 mt-2 bg-sky-600 hover:bg-sky-700 active:bg-sky-800 disabled:bg-slate-300 text-white font-bold text-xs uppercase tracking-wider rounded-lg shadow-sm cursor-pointer disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-1.5"
          >
            {isSubmittingRemark ? 'Submitting...' : 'Submit Remark'}
          </button>

          {remarkStatus && (
            <div
              id="remarkStatus"
              className={`mt-1.5 text-xs font-semibold text-center min-h-4 ${
                remarkStatus.isError ? 'text-red-500' : 'text-emerald-700'
              }`}
            >
              {remarkStatus.message}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
