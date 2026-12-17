import React, { useEffect, useRef, useState } from 'react';
import { BarChart3, ShieldCheck, KeyRound, Loader2, ArrowLeft } from 'lucide-react';
import {
  loginUser,
  registerUser,
  verifyMfaLogin,
  verifyMfaSetup,
  type AuthUser,
  exchangeMicrosoftSignIn,
  microsoftSignInEnabled,
  microsoftSignInUrl,
} from '../api';

interface LoginPageProps {
  onAuthSuccess: (user: AuthUser, token: string, sessionId: string) => void;
}

type Step = 'login' | 'register' | 'mfa_setup' | 'mfa_verify';

function authErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === 'object' && error !== null) {
    const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return fallback;
}

interface AuthResponse {
  access_token: string;
  session_id: string;
  user: AuthUser;
}

export default function LoginPage({ onAuthSuccess }: LoginPageProps) {
  const [microsoftEnabled, setMicrosoftEnabled] = useState(false);
  const exchanged = useRef(false);
  const [step, setStep] = useState<Step>('login');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [otpCode, setOtpCode] = useState('');

  const [mfaToken, setMfaToken] = useState('');
  const [qrDataUri, setQrDataUri] = useState('');
  const [manualSecret, setManualSecret] = useState('');
  const [backupCodes, setBackupCodes] = useState<string[]>([]);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const clearAuthenticationFields = () => {
    setFullName('');
    setEmail('');
    setPassword('');
    setConfirmPassword('');
    setOtpCode('');
    setMfaToken('');
    setQrDataUri('');
    setManualSecret('');
    setBackupCodes([]);
  };

  const finishAuth = (data: AuthResponse) => {
    clearAuthenticationFields();
    localStorage.setItem('aba_token', data.access_token);
    localStorage.setItem('aba_session_id', data.session_id);
    localStorage.setItem('aba_user', JSON.stringify(data.user));
    onAuthSuccess(data.user, data.access_token, data.session_id);
  };

  useEffect(() => {
    microsoftSignInEnabled().then(setMicrosoftEnabled).catch(() => {});
    const code = new URLSearchParams(window.location.hash.slice(1)).get('entra_code');
    if (code && !exchanged.current) {
      exchanged.current = true;
      window.history.replaceState({}, '', window.location.pathname);
      setLoading(true);
      exchangeMicrosoftSignIn(code).then(finishAuth)
        .catch(() => setError('Microsoft sign-in could not be completed. Please sign in again.'))
        .finally(() => setLoading(false));
    }
  }, []);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const data = await loginUser(email, password);
      setPassword('');
      setEmail('');
      setMfaToken(data.mfa_token);
      if (data.mfa_setup_required) {
        setQrDataUri(data.qr_code_data_uri);
        setManualSecret(data.manual_secret);
        setStep('mfa_setup');
      } else {
        setStep('mfa_verify');
      }
    } catch (err: unknown) {
      setPassword('');
      setError(authErrorMessage(err, 'Login failed.'));
    } finally {
      setLoading(false);
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirmPassword) {
      setError('The password entries do not match.');
      setConfirmPassword('');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await registerUser(fullName, email, password);
      setFullName('');
      setEmail('');
      setPassword('');
      setConfirmPassword('');
      setMfaToken(data.mfa_token);
      setQrDataUri(data.qr_code_data_uri);
      setManualSecret(data.manual_secret);
      setBackupCodes(data.backup_codes || []);
      setStep('mfa_setup');
    } catch (err: unknown) {
      setPassword('');
      setConfirmPassword('');
      setError(authErrorMessage(err, 'Registration failed.'));
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const data =
        step === 'mfa_setup'
          ? await verifyMfaSetup(mfaToken, otpCode)
          : await verifyMfaLogin(mfaToken, otpCode);
      finishAuth(data);
    } catch (err: unknown) {
      setOtpCode('');
      setError(authErrorMessage(err, 'Invalid authenticator code.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F6F6F4] flex items-center justify-center p-4 font-sans text-stone-900">
      <div className="w-full max-w-md bg-white border border-stone-200 rounded-2xl shadow-sm p-7 space-y-6">
        {/* Brand Header */}
        <div className="flex flex-col items-center text-center space-y-2">
          <div className="w-10 h-10 rounded-xl bg-[#176B63] flex items-center justify-center shadow-xs">
            <BarChart3 className="w-5 h-5 text-white" />
          </div>
          <h1 className="text-xl font-semibold tracking-tight">AI Data Analyst</h1>
          <p className="text-xs text-stone-500">
            Enterprise Autonomous BI · Microsoft Authenticator Protected
          </p>
        </div>

        {error && (
          <div className="p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-xs">
            {error}
          </div>
        )}

        {/* STEP 1: SIGN IN */}
        {step === 'login' && microsoftEnabled && <a href={microsoftSignInUrl}
          className="block rounded-xl border border-stone-200 px-4 py-3 text-center text-sm font-semibold">
          Sign in with Microsoft
        </a>}
        {step === 'login' && (
          <form onSubmit={handleLogin} className="space-y-4" autoComplete="on">
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">Work Email</label>
              <input
                type="email"
                name="username"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="analyst@company.com"
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">Password</label>
              <input
                type="password"
                name="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full flex items-center justify-center gap-2 bg-[#176B63] hover:bg-[#13564F] disabled:opacity-50 text-white text-sm font-medium py-2.5 rounded-xl transition cursor-pointer"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Continue to Authenticator
            </button>
            <p className="text-xs text-center text-stone-500">
              First time here?{' '}
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  clearAuthenticationFields();
                  setStep('register');
                }}
                className="text-[#176B63] font-medium hover:underline cursor-pointer"
              >
                Create an account
              </button>
            </p>
          </form>
        )}

        {/* STEP 2: REGISTER */}
        {step === 'register' && (
          <form onSubmit={handleRegister} className="space-y-4" autoComplete="on">
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">Full Name</label>
              <input
                type="text"
                name="name"
                autoComplete="name"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Enter your full name"
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">Work Email</label>
              <input
                type="email"
                name="username"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="analyst@company.com"
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">
                Password (min 8 chars)
              </label>
              <input
                type="password"
                name="password"
                autoComplete="new-password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">Confirm password</label>
              <input
                type="password"
                name="new-password-confirmation"
                autoComplete="new-password"
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="w-full border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 text-sm outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={loading || password !== confirmPassword}
              className="w-full flex items-center justify-center gap-2 bg-[#176B63] hover:bg-[#13564F] disabled:opacity-50 text-white text-sm font-medium py-2.5 rounded-xl transition cursor-pointer"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Create Account & Set Up MFA
            </button>
            <p className="text-xs text-center text-stone-500">
              Already have an account?{' '}
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  clearAuthenticationFields();
                  setStep('login');
                }}
                className="text-[#176B63] font-medium hover:underline cursor-pointer"
              >
                Sign in
              </button>
            </p>
          </form>
        )}

        {/* STEP 3: MICROSOFT AUTHENTICATOR QR ENROLLMENT */}
        {step === 'mfa_setup' && (
          <form onSubmit={handleVerifyMfa} className="space-y-4">
            <div className="bg-[#FAFAF9] border border-stone-200 rounded-xl p-4 text-center space-y-2.5">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#176B63]">
                <ShieldCheck className="w-4 h-4" />
                Scan with Microsoft Authenticator
              </div>
              {qrDataUri && (
                <img
                  src={qrDataUri}
                  alt="Microsoft Authenticator QR Code"
                  className="w-44 h-44 mx-auto rounded-lg border border-stone-200 bg-white p-1"
                />
              )}
              <p className="text-[11px] text-stone-500">
                Or enter key manually:{' '}
                <code className="font-mono bg-stone-200/70 px-1.5 py-0.5 rounded text-stone-800">
                  {manualSecret}
                </code>
              </p>
            </div>

            {backupCodes.length > 0 && (
              <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 text-[11px] text-amber-900">
                <p className="font-semibold mb-1">Save these one-time backup codes:</p>
                <div className="grid grid-cols-3 gap-1 font-mono">
                  {backupCodes.map((c) => (
                    <span key={c} className="bg-white/80 px-1.5 py-0.5 rounded text-center">
                      {c}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">
                Enter 6-digit code from Microsoft Authenticator
              </label>
              <input
                type="text"
                name="one-time-code"
                autoComplete="one-time-code"
                inputMode="numeric"
                maxLength={6}
                required
                value={otpCode}
                onChange={(e) => setOtpCode(e.target.value)}
                placeholder="123456"
                className="w-full text-center tracking-[0.4em] font-mono text-lg border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={loading || otpCode.length < 6}
              className="w-full flex items-center justify-center gap-2 bg-[#176B63] hover:bg-[#13564F] disabled:opacity-50 text-white text-sm font-medium py-2.5 rounded-xl transition cursor-pointer"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Verify & Enter Workspace
            </button>
          </form>
        )}

        {/* STEP 4: MICROSOFT AUTHENTICATOR LOGIN OTP */}
        {step === 'mfa_verify' && (
          <form onSubmit={handleVerifyMfa} className="space-y-4">
            <div className="flex items-center gap-2 text-xs text-stone-600 bg-[#E6F2F0]/60 px-3 py-2.5 rounded-xl">
              <KeyRound className="w-4 h-4 text-[#176B63] shrink-0" />
              <span>Open Microsoft Authenticator and enter the 6-digit code (or a backup code).</span>
            </div>

            <div>
              <input
                type="text"
                name="one-time-code"
                autoComplete="one-time-code"
                required
                value={otpCode}
                onChange={(e) => setOtpCode(e.target.value)}
                placeholder="6-digit code"
                className="w-full text-center tracking-[0.35em] font-mono text-lg border border-stone-200 focus:border-[#176B63] rounded-xl px-3.5 py-2.5 outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={loading || !otpCode.trim()}
              className="w-full flex items-center justify-center gap-2 bg-[#176B63] hover:bg-[#13564F] disabled:opacity-50 text-white text-sm font-medium py-2.5 rounded-xl transition cursor-pointer"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Verify & Sign In
            </button>

            <button
              type="button"
              onClick={() => {
                clearAuthenticationFields();
                setError(null);
                setStep('login');
              }}
              className="w-full inline-flex items-center justify-center gap-1.5 text-xs text-stone-500 hover:text-stone-800 cursor-pointer"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              Back to password login
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
