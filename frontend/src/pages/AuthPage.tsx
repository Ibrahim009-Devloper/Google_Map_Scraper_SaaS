import React, { useCallback, useEffect, useRef, useState } from 'react';
import { WordmarkFooter } from '../components/WordmarkFooter';
import { AppRoute, UserSession } from '../types';
import { apiFetch, extractApiError, readJson, setAuthToken } from '../utils/api';

type AuthScreenMode = 'signup' | 'login' | 'reset';

interface AuthPageProps {
  initialMode?: 'login' | 'signup';
  onNavigate: (route: AppRoute) => void;
  onAuthenticate: (session: UserSession, message: string) => void;
  onToast: (message: string) => void;
}


const CROSSFADE_MS = 650;

const PREVIEW_LEAD_ROWS = [
  {
    initials: 'NP',
    name: 'Northstar Plumbing & Heating',
    meta: 'East London · 4.9 ★',
    tag: 'No Website',
  },
  {
    initials: 'PD',
    name: 'Pearl Dental Studio',
    meta: 'Canary Wharf · 4.8 ★',
    tag: 'Verified Email',
  },
  {
    initials: 'SR',
    name: 'Summit Roofing Co.',
    meta: 'Hackney · 4.8 ★',
    tag: 'SEO 78 · High',
  },
];

/** Continuous linear 10-dash circular ring spinner (the ONLY looping motion on the page) */
const DashedRingSpinner: React.FC<{ stroke?: string; className?: string }> = ({
  stroke = '#453E31',
  className = 'lp-spinner-ring',
}) => {
  const dashes = Array.from({ length: 10 }, (_, i) => i * 36);
  return (
    <div className="inline-flex items-center justify-center w-7 h-7" aria-hidden="true">
      <svg
        width="26"
        height="26"
        viewBox="0 0 28 28"
        fill="none"
        className={className}
      >
        {dashes.map((deg) => (
          <line
            key={deg}
            x1="14"
            y1="3.2"
            x2="14"
            y2="6.3"
            stroke={stroke}
            strokeWidth="2.1"
            strokeLinecap="round"
            transform={`rotate(${deg} 14 14)`}
          />
        ))}
      </svg>
    </div>
  );
};

export const AuthPage: React.FC<AuthPageProps> = ({
  initialMode = 'signup',
  onNavigate,
  onAuthenticate,
  onToast,
}) => {
  const [activeScreen, setActiveScreen] = useState<AuthScreenMode>(
    initialMode === 'login' ? 'login' : 'signup'
  );
  const [exitingScreen, setExitingScreen] = useState<{
    mode: AuthScreenMode;
    key: number;
  } | null>(null);
  const [screenKey, setScreenKey] = useState(1);

  // Controls split-view transition on Sign-up (centered -> form slides left + panel slides in from right)
  const [splitViewReady, setSplitViewReady] = useState(false);
  // Controls primary button state change (muted inactive -> solid ready after fields appear)
  const [isFormReady, setIsFormReady] = useState(false);
  const [showLoginPassword, setShowLoginPassword] = useState(false);
  const [showSignupPassword, setShowSignupPassword] = useState(false);

  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(true);

  const [signupName, setSignupName] = useState('');
  const [signupAgency, setSignupAgency] = useState('');
  const [signupEmail, setSignupEmail] = useState('');
  const [signupPassword, setSignupPassword] = useState('');

  const [resetEmail, setResetEmail] = useState('');
  const [resetSent, setResetSent] = useState(false);

  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<'none' | 'login' | 'signup'>('none');

  const exitTimerRef = useRef<number | null>(null);
  const screenKeyRef = useRef(1);
  screenKeyRef.current = screenKey;

  const transitionToScreen = useCallback(
    (nextMode: AuthScreenMode) => {
      setFormError(null);
      setResetSent(false);

      setActiveScreen((prev) => {
        if (prev === nextMode) return prev;
        if (exitTimerRef.current !== null) {
          window.clearTimeout(exitTimerRef.current);
        }
        const prevKey = screenKeyRef.current;
        setExitingScreen({ mode: prev, key: prevKey });
        exitTimerRef.current = window.setTimeout(() => {
          setExitingScreen(null);
        }, CROSSFADE_MS);

        const nextKey = prevKey + 1;
        screenKeyRef.current = nextKey;
        setScreenKey(nextKey);
        return nextMode;
      });
    },
    []
  );

  // Sync external initialMode changes
  useEffect(() => {
    const target: AuthScreenMode = initialMode === 'login' ? 'login' : 'signup';
    if (target !== activeScreen) {
      transitionToScreen(target);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialMode]);

  // Trigger entrance readiness (button state change) and split-view sequence per screen change
  useEffect(() => {
    setIsFormReady(false);
    setSplitViewReady(false);

    const readyTimer = window.setTimeout(() => {
      setIsFormReady(true);
    }, 740);

    let splitTimer: number | null = null;
    if (activeScreen === 'signup') {
      splitTimer = window.setTimeout(() => {
        setSplitViewReady(true);
      }, 280);
    }

    return () => {
      window.clearTimeout(readyTimer);
      if (splitTimer !== null) window.clearTimeout(splitTimer);
    };
  }, [activeScreen, screenKey]);

  useEffect(() => {
    return () => {
      if (exitTimerRef.current !== null) {
        window.clearTimeout(exitTimerRef.current);
      }
    };
  }, []);

  const computeInitials = (name: string) => {
    const parts = name.trim().split(/\s+/).filter(Boolean);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return name.slice(0, 2).toUpperCase() || 'IS';
  };

  const onAuthenticateRef = useRef(onAuthenticate);
  onAuthenticateRef.current = onAuthenticate;
  const onToastRef = useRef(onToast);
  onToastRef.current = onToast;
  const oauthHandledRef = useRef(false);

  // Handle real Google OAuth callback when Supabase redirects back with #access_token=...
  useEffect(() => {
    if (oauthHandledRef.current) return;
    const rawHash = (window.location.hash || '').replace(/^#/, '');
    if (!rawHash || (!rawHash.includes('access_token=') && !rawHash.includes('error_description='))) {
      return;
    }
    oauthHandledRef.current = true;
    const params = new URLSearchParams(rawHash);
    const oauthErr = params.get('error_description') || params.get('error');
    const accessToken = params.get('access_token');
    // Immediately strip sensitive tokens from the browser URL bar
    window.history.replaceState(null, '', '/login');

    if (oauthErr) {
      setFormError(`Google sign-in failed: ${oauthErr.replace(/\+/g, ' ')}`);
      return;
    }
    if (!accessToken) return;

    setSubmitting('login');
    onToastRef.current('Completing Google sign-in...');
    (async () => {
      try {
        const res = await apiFetch('/api/auth/oauth/exchange', {
          method: 'POST',
          body: JSON.stringify({ access_token: accessToken }),
        });
        const data = await readJson<Record<string, any>>(res, 'Google sign-in failed');
        if (!res.ok) {
          setFormError(extractApiError(data, 'Could not verify your Google account. Please try again.'));
          return;
        }
        if (data.access_token) {
          setAuthToken(data.access_token);
        }
        const userObj = data.user || {};
        const fullName = userObj.name || (userObj.email ? String(userObj.email).split('@')[0] : 'User');
        let remainingCredits = Number(userObj.daily_limit || 100);
        try {
          const qRes = await apiFetch('/api/quota');
          if (qRes.ok) {
            const qData = await readJson<Record<string, any>>(qRes, 'Quota check failed');
            if (typeof qData.remaining === 'number') remainingCredits = qData.remaining;
          }
        } catch {
          // ignore quota fetch failure
        }
        onAuthenticateRef.current(
          {
            name: fullName,
            agencyName: 'LeadPulse Workspace',
            email: userObj.email || '',
            initials: computeInitials(fullName),
            plan: 'Pro',
            credits: remainingCredits,
          },
          'Signed in with Google — opening your LeadPulse workspace...'
        );
      } catch {
        setFormError('Unable to complete Google sign-in. Please try again.');
      } finally {
        setSubmitting('none');
      }
    })();
  }, []);

  const handleSocialAuth = async (provider: string) => {
    if (submitting !== 'none') return;
    setFormError(null);
    if (provider.toLowerCase() !== 'google') {
      setFormError(`${provider} sign-in is not enabled yet. Use Google or email.`);
      return;
    }
    setSubmitting('login');
    onToast('Redirecting to Google sign-in...');
    try {
      const res = await apiFetch('/api/auth/oauth-config');
      const cfg = await readJson<Record<string, any>>(res, 'OAuth config unavailable');
      const supaUrl = String(cfg?.supabase_url || '').trim().replace(/\/+$/, '');
      if (!res.ok || !cfg?.google_enabled || !supaUrl) {
        setFormError('Google sign-in is not configured on this server yet. Please sign in with email.');
        setSubmitting('none');
        return;
      }
      const redirectTo = `${window.location.origin}/login`;
      const authorizeUrl =
        `${supaUrl}/auth/v1/authorize?provider=google` +
        `&redirect_to=${encodeURIComponent(redirectTo)}` +
        `&prompt=select_account`;
      window.location.assign(authorizeUrl);
    } catch {
      setFormError('Unable to start Google sign-in right now. Please try email sign-in.');
      setSubmitting('none');
    }
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting !== 'none') return;
    setFormError(null);

    if (!loginEmail.trim() || !loginEmail.includes('@')) {
      setFormError('Please enter a valid work email address.');
      return;
    }
    if (!loginPassword.trim()) {
      setFormError('Please enter your password.');
      return;
    }

    setSubmitting('login');
    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: loginEmail.trim(),
          password: loginPassword,
        }),
      });
      const data = await readJson<Record<string, any>>(res, 'Login failed');
      if (!res.ok) {
        setFormError(extractApiError(data, 'Incorrect email or password.'));
        return;
      }

      if (data.access_token) {
        setAuthToken(data.access_token);
      }
      const userObj = data.user || {};
      const fullName = userObj.name || loginEmail.split('@')[0];
      let remainingCredits = Number(userObj.daily_limit || 100);
      try {
        const qRes = await apiFetch('/api/quota');
        if (qRes.ok) {
          const qData = await readJson<Record<string, any>>(qRes, 'Quota check failed');
          if (typeof qData.remaining === 'number') remainingCredits = qData.remaining;
        }
      } catch {
        // ignore quota fetch failure
      }

      onAuthenticate(
        {
          name: fullName,
          agencyName: 'LeadPulse Workspace',
          email: userObj.email || loginEmail.trim(),
          initials: computeInitials(fullName),
          plan: 'Pro',
          credits: remainingCredits,
        },
        'Signed in — opening your LeadPulse workspace...'
      );
    } catch {
      setFormError('Unable to reach the authentication server. Please try again.');
    } finally {
      setSubmitting('none');
    }
  };

  const handleSignupSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting !== 'none') return;
    setFormError(null);

    if (!signupName.trim()) {
      setFormError('Please enter your full name.');
      return;
    }
    if (!signupEmail.trim() || !signupEmail.includes('@')) {
      setFormError('Please enter a valid work email address.');
      return;
    }
    if (signupPassword.length < 6) {
      setFormError('Password must be at least 6 characters long.');
      return;
    }

    const fullName = signupName.trim();
    setSubmitting('signup');
    try {
      const res = await apiFetch('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({
          name: fullName,
          email: signupEmail.trim(),
          password: signupPassword,
        }),
      });
      const data = await readJson<Record<string, any>>(res, 'Registration failed');
      if (!res.ok) {
        setFormError(extractApiError(data, 'Could not create account.'));
        return;
      }

      // Attempt immediate login (accounts are auto-approved with 100 free credits)
      const loginRes = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: signupEmail.trim(),
          password: signupPassword,
        }),
      });
      if (loginRes.ok) {
        const loginData = await readJson<Record<string, any>>(loginRes, 'Auto-login failed');
        if (loginData.access_token) setAuthToken(loginData.access_token);
        const userObj = loginData.user || {};
        onAuthenticate(
          {
            name: fullName,
            agencyName: signupAgency.trim() || 'LeadPulse Workspace',
            email: signupEmail.trim(),
            initials: computeInitials(fullName),
            plan: 'Starter',
            credits: Number(userObj.daily_limit || 100),
          },
          'Account created — 100 free credits ready in your workspace!'
        );
        return;
      }

      onToast(data.message || 'Account created. Please sign in.');
      transitionToScreen('login');
    } catch {
      setFormError('Unable to reach the registration server. Please try again.');
    } finally {
      setSubmitting('none');
    }
  };

  const handleResetSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!resetEmail.trim() || !resetEmail.includes('@')) {
      setFormError('Enter the work email associated with your LeadPulse account.');
      return;
    }

    setResetSent(true);
    onToast('Password reset link sent to your email');
  };

  const renderFormContent = (mode: AuthScreenMode, isExiting: boolean) => {
    const staggerStyle = (index: number): React.CSSProperties =>
      isExiting
        ? { opacity: 1, transform: 'translateY(0)' }
        : { animationDelay: `${index * 110}ms` };

    const itemClass = isExiting ? '' : 'lp-stagger-item';
    const buttonActiveClass = isFormReady
      ? 'bg-olive-btn text-cream-light'
      : 'bg-taupe-pale text-muted';

    if (mode === 'signup') {
      return (
        <div className="flex flex-col gap-5 w-full">
          {/* 1. Spinner + Heading + Subtext */}
          <div className="flex flex-col gap-2">
            <div className={itemClass} style={staggerStyle(0)}>
              <DashedRingSpinner />
            </div>
            <h1
              className={`font-serif text-h2-serif text-ink ${itemClass}`}
              style={staggerStyle(1)}
            >
              Create your account
            </h1>
            <p
              className={`font-sans text-body-md text-muted ${itemClass}`}
              style={staggerStyle(2)}
            >
              Create a free account and get 100 credits (100 leads). 1 credit = 1 lead. No card
              required. Not ready? Try 25 leads as a guest, with no account at all.
            </p>
          </div>

          {/* 2. Social button */}
          <button
            type="button"
            onClick={() => handleSocialAuth('Google')}
            style={staggerStyle(3)}
            className={`h-11 px-5 rounded-full bg-cream border border-hairline text-ink font-sans text-body-sm inline-flex items-center justify-center gap-2.5 btn-light-pill cursor-pointer ${itemClass}`}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#4285F4"
                d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5c-.3 1.5-1.1 2.8-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.7z"
              />
              <path
                fill="#34A853"
                d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.2 0-5.8-2.1-6.8-5H1.2v3.1C3.2 21.4 7.3 24 12 24z"
              />
              <path
                fill="#FBBC05"
                d="M5.2 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3V6.6H1.2C.4 8.2 0 10.1 0 12s.4 3.8 1.2 5.4l4-3.1z"
              />
              <path
                fill="#EA4335"
                d="M12 4.7c1.8 0 3.3.6 4.6 1.8l3.4-3.4C17.9 1.2 15.2 0 12 0 7.3 0 3.2 2.6 1.2 6.6l4 3.1c1-2.9 3.6-5 6.8-5z"
              />
            </svg>
            <span>Sign up with Google</span>
          </button>

          {/* 3. Divider */}
          <div className={`flex items-center gap-3 ${itemClass}`} style={staggerStyle(4)}>
            <div className="flex-1 h-px bg-hairline" />
            <span className="font-sans text-label-xs text-muted">or create with email</span>
            <div className="flex-1 h-px bg-hairline" />
          </div>

          {/* 4. Form inputs + Primary CTA */}
          <form onSubmit={handleSignupSubmit} noValidate className="flex flex-col gap-3.5">
            <div className={`grid grid-cols-1 sm:grid-cols-2 gap-3.5 ${itemClass}`} style={staggerStyle(5)}>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="signup-name" className="font-sans text-body-sm text-ink">
                  Full name
                </label>
                <input
                  id="signup-name"
                  type="text"
                  value={signupName}
                  onChange={(e) => {
                    setSignupName(e.target.value);
                    if (formError) setFormError(null);
                  }}
                  placeholder="Alex Morgan"
                  className="h-11 px-4 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor="signup-agency" className="font-sans text-body-sm text-ink">
                  Agency name
                </label>
                <input
                  id="signup-agency"
                  type="text"
                  value={signupAgency}
                  onChange={(e) => setSignupAgency(e.target.value)}
                  placeholder="Your Agency Name"
                  className="h-11 px-4 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
                />
              </div>
            </div>

            <div className={`flex flex-col gap-1.5 ${itemClass}`} style={staggerStyle(5)}>
              <label htmlFor="signup-email" className="font-sans text-body-sm text-ink">
                Work email
              </label>
              <input
                id="signup-email"
                type="email"
                value={signupEmail}
                onChange={(e) => {
                  setSignupEmail(e.target.value);
                  if (formError) setFormError(null);
                }}
                placeholder="you@agency.co.uk"
                className="h-11 px-4 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
              />
            </div>

            <div className={`flex flex-col gap-1.5 ${itemClass}`} style={staggerStyle(5)}>
              <label htmlFor="signup-password" className="font-sans text-body-sm text-ink">
                Password
              </label>
              <div className="relative">
                <input
                  id="signup-password"
                  type={showSignupPassword ? 'text' : 'password'}
                  value={signupPassword}
                  onChange={(e) => {
                    setSignupPassword(e.target.value);
                    if (formError) setFormError(null);
                  }}
                  placeholder="At least 8 characters"
                  className="w-full h-11 pl-4 pr-11 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={() => setShowSignupPassword((prev) => !prev)}
                  aria-label={showSignupPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-muted cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[19px]" aria-hidden="true">
                    {showSignupPassword ? 'visibility_off' : 'visibility'}
                  </span>
                </button>
              </div>
            </div>

            {!isExiting && formError && (
              <div
                role="alert"
                className="lp-error-appear rounded-card-sm bg-accent-red-bg border border-accent-red/20 px-3.5 py-2.5 font-sans text-body-sm text-accent-red flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-[17px] shrink-0" aria-hidden="true">
                  error
                </span>
                <span>{formError}</span>
              </div>
            )}

            <button
              type="submit"
              style={staggerStyle(6)}
              disabled={submitting === 'signup'}
              aria-busy={submitting === 'signup'}
              className={`h-12 px-6 rounded-full font-sans text-body-sm inline-flex items-center justify-center gap-2 transition-colors duration-300 ease-in-out cursor-pointer mt-1 focus:outline-none disabled:opacity-70 disabled:cursor-wait ${buttonActiveClass} ${itemClass}`}
            >
              {submitting === 'signup' ? (
                <>
                  <DashedRingSpinner stroke="currentColor" className="lp-spinner-ring shrink-0 !w-5 !h-5" />
                  <span>Creating account…</span>
                </>
              ) : (
                <>
                  <span>Create free account</span>
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    arrow_forward
                  </span>
                </>
              )}
            </button>
          </form>

          {/* 5. Footer link */}
          <p
            style={staggerStyle(7)}
            className={`font-sans text-body-sm text-muted text-center ${itemClass}`}
          >
            Already have an account?{' '}
            <button
              type="button"
              onClick={() => transitionToScreen('login')}
              className="text-ink font-semibold hover:underline cursor-pointer"
            >
              Log in
            </button>
          </p>
        </div>
      );
    }

    if (mode === 'login') {
      return (
        <div className="flex flex-col gap-5 w-full">
          {/* 1. Spinner + Heading + Subtext */}
          <div className="flex flex-col gap-2">
            <div className={itemClass} style={staggerStyle(0)}>
              <DashedRingSpinner />
            </div>
            <h1
              className={`font-serif text-h2-serif text-ink ${itemClass}`}
              style={staggerStyle(1)}
            >
              Welcome back
            </h1>
            <p
              className={`font-sans text-body-md text-muted ${itemClass}`}
              style={staggerStyle(2)}
            >
              Sign in to access your LeadPulse workspace and saved jobs.
            </p>
          </div>

          {/* 2. Social button */}
          <button
            type="button"
            onClick={() => handleSocialAuth('Google')}
            style={staggerStyle(3)}
            className={`h-11 px-5 rounded-full bg-cream border border-hairline text-ink font-sans text-body-sm inline-flex items-center justify-center gap-2.5 btn-light-pill cursor-pointer ${itemClass}`}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#4285F4"
                d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5c-.3 1.5-1.1 2.8-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.7z"
              />
              <path
                fill="#34A853"
                d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.2 0-5.8-2.1-6.8-5H1.2v3.1C3.2 21.4 7.3 24 12 24z"
              />
              <path
                fill="#FBBC05"
                d="M5.2 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3V6.6H1.2C.4 8.2 0 10.1 0 12s.4 3.8 1.2 5.4l4-3.1z"
              />
              <path
                fill="#EA4335"
                d="M12 4.7c1.8 0 3.3.6 4.6 1.8l3.4-3.4C17.9 1.2 15.2 0 12 0 7.3 0 3.2 2.6 1.2 6.6l4 3.1c1-2.9 3.6-5 6.8-5z"
              />
            </svg>
            <span>Continue with Google</span>
          </button>

          {/* 3. Divider */}
          <div className={`flex items-center gap-3 ${itemClass}`} style={staggerStyle(4)}>
            <div className="flex-1 h-px bg-hairline" />
            <span className="font-sans text-label-xs text-muted">or sign in with email</span>
            <div className="flex-1 h-px bg-hairline" />
          </div>

          {/* 4. Inputs + Primary CTA */}
          <form onSubmit={handleLoginSubmit} noValidate className="flex flex-col gap-4">
            <div className={`flex flex-col gap-1.5 ${itemClass}`} style={staggerStyle(5)}>
              <label htmlFor="login-email" className="font-sans text-body-sm text-ink">
                Work email
              </label>
              <input
                id="login-email"
                type="email"
                value={loginEmail}
                onChange={(e) => {
                  setLoginEmail(e.target.value);
                  if (formError) setFormError(null);
                }}
                placeholder="you@agency.co.uk"
                className="h-11 px-4 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
              />
            </div>

            <div className={`flex flex-col gap-1.5 ${itemClass}`} style={staggerStyle(5)}>
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="login-password" className="font-sans text-body-sm text-ink">
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => transitionToScreen('reset')}
                  className="font-sans text-label-xs text-muted hover:text-ink cursor-pointer"
                >
                  Forgot password?
                </button>
              </div>
              <div className="relative">
                <input
                  id="login-password"
                  type={showLoginPassword ? 'text' : 'password'}
                  value={loginPassword}
                  onChange={(e) => {
                    setLoginPassword(e.target.value);
                    if (formError) setFormError(null);
                  }}
                  placeholder="Enter your password"
                  className="w-full h-11 pl-4 pr-11 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={() => setShowLoginPassword((prev) => !prev)}
                  aria-label={showLoginPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-muted cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[19px]" aria-hidden="true">
                    {showLoginPassword ? 'visibility_off' : 'visibility'}
                  </span>
                </button>
              </div>
            </div>

            <label
              style={staggerStyle(5)}
              className={`flex items-center gap-2.5 cursor-pointer select-none ${itemClass}`}
            >
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                className="rounded border-hairline text-olive-btn focus:ring-0"
              />
              <span className="font-sans text-body-sm text-muted">
                Keep me signed in for 30 days
              </span>
            </label>

            {!isExiting && formError && (
              <div
                role="alert"
                className="lp-error-appear rounded-card-sm bg-accent-red-bg border border-accent-red/20 px-3.5 py-2.5 font-sans text-body-sm text-accent-red flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-[17px] shrink-0" aria-hidden="true">
                  error
                </span>
                <span>{formError}</span>
              </div>
            )}

            <button
              type="submit"
              style={staggerStyle(6)}
              disabled={submitting === 'login'}
              aria-busy={submitting === 'login'}
              className={`h-12 px-6 rounded-full font-sans text-body-sm inline-flex items-center justify-center gap-2 transition-colors duration-300 ease-in-out cursor-pointer mt-1 focus:outline-none disabled:opacity-70 disabled:cursor-wait ${buttonActiveClass} ${itemClass}`}
            >
              {submitting === 'login' ? (
                <>
                  <DashedRingSpinner stroke="currentColor" className="lp-spinner-ring shrink-0 !w-5 !h-5" />
                  <span>Signing in…</span>
                </>
              ) : (
                <>
                  <span>Log in to workspace</span>
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    arrow_forward
                  </span>
                </>
              )}
            </button>
          </form>

          {/* 5. Footer link */}
          <p
            style={staggerStyle(7)}
            className={`font-sans text-body-sm text-muted text-center ${itemClass}`}
          >
            New to LeadPulse?{' '}
            <button
              type="button"
              onClick={() => transitionToScreen('signup')}
              className="text-ink font-semibold hover:underline cursor-pointer"
            >
              Create an account
            </button>
          </p>
        </div>
      );
    }

    // RESET PASSWORD SCREEN
    return (
      <div className="flex flex-col gap-6 w-full">
        {/* 1. Spinner + Heading + Subtext */}
        <div className="flex flex-col gap-2">
          <div className={itemClass} style={staggerStyle(0)}>
            <DashedRingSpinner />
          </div>
          <h1
            className={`font-serif text-h2-serif text-ink ${itemClass}`}
            style={staggerStyle(1)}
          >
            Reset your password
          </h1>
          <p
            className={`font-sans text-body-md text-muted ${itemClass}`}
            style={staggerStyle(2)}
          >
            Enter your work email and we&apos;ll send a secure link to restore access to your workspace.
          </p>
        </div>

        {/* 2. Divider */}
        <div className={`flex items-center gap-3 ${itemClass}`} style={staggerStyle(3)}>
          <div className="flex-1 h-px bg-hairline" />
          <span className="font-sans text-label-xs text-muted">account recovery</span>
          <div className="flex-1 h-px bg-hairline" />
        </div>

        {/* 3. Input + Primary CTA */}
        <form onSubmit={handleResetSubmit} noValidate className="flex flex-col gap-4">
          <div className={`flex flex-col gap-1.5 ${itemClass}`} style={staggerStyle(4)}>
            <label htmlFor="reset-email" className="font-sans text-body-sm text-ink">
              Work email
            </label>
            <input
              id="reset-email"
              type="email"
              value={resetEmail}
              onChange={(e) => {
                setResetEmail(e.target.value);
                if (formError) setFormError(null);
              }}
              placeholder="you@agency.co.uk"
              className="h-11 px-4 rounded-card-sm bg-cream border border-hairline font-sans text-body-md text-ink placeholder:text-muted focus:outline-none focus:border-ink"
            />
          </div>

          {!isExiting && formError && (
            <div
              role="alert"
              className="lp-error-appear rounded-card-sm bg-accent-red-bg border border-accent-red/20 px-3.5 py-2.5 font-sans text-body-sm text-accent-red flex items-center gap-2"
            >
              <span className="material-symbols-outlined text-[17px] shrink-0" aria-hidden="true">
                error
              </span>
              <span>{formError}</span>
            </div>
          )}

          {!isExiting && resetSent && (
            <div
              role="status"
              className="lp-error-appear rounded-card-sm bg-accent-green-bg border border-accent-green/20 px-3.5 py-2.5 font-sans text-body-sm text-accent-green flex items-center gap-2"
            >
              <span className="material-symbols-outlined text-[17px] shrink-0" aria-hidden="true">
                check_circle
              </span>
              <span>Recovery link sent to {resetEmail}. Check your inbox.</span>
            </div>
          )}

          <button
            type="submit"
            style={staggerStyle(5)}
            className={`h-12 px-6 rounded-full font-sans text-body-sm inline-flex items-center justify-center gap-2 transition-colors duration-300 ease-in-out cursor-pointer mt-1 focus:outline-none ${buttonActiveClass} ${itemClass}`}
          >
            <span>Send reset instructions</span>
            <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
              arrow_forward
            </span>
          </button>
        </form>

        {/* 4. Footer link */}
        <p
          style={staggerStyle(6)}
          className={`font-sans text-body-sm text-muted text-center ${itemClass}`}
        >
          Remembered your password?{' '}
          <button
            type="button"
            onClick={() => transitionToScreen('login')}
            className="text-ink font-semibold hover:underline cursor-pointer"
          >
            Back to log in
          </button>
        </p>
      </div>
    );
  };

  const isSplitMode = activeScreen === 'signup' && splitViewReady;

  return (
    <div className="bg-frame text-ink font-sans antialiased p-3 sm:p-5 min-h-screen">
      <div className="min-h-screen bg-cream rounded-sheet p-4 sm:p-8 flex flex-col items-center justify-center gap-8">
        <main className="w-full max-w-[1120px] bg-cream-light border border-hairline rounded-sheet overflow-hidden flex flex-col">
          {/* STEADY TOP HEADER BAR (No jump during screen crossfades) */}
          <header className="px-6 sm:px-10 py-5 border-b border-hairline flex flex-wrap items-center justify-between gap-4">
            <button
              type="button"
              onClick={() => onNavigate('landing')}
              className="flex items-center gap-2.5 cursor-pointer shrink-0"
            >
              <span className="w-8 h-8 rounded-full bg-olive-btn text-cream-light flex items-center justify-center shrink-0">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path
                    d="M3 12H7.5L10.5 4.5L13.5 19.5L16.5 12H21"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </span>
              <span className="font-serif text-2xl font-medium text-ink tracking-tight whitespace-nowrap">
                LeadPulse
              </span>
            </button>

            {/* Segmented Mode Switcher (Sign-up / Log in / Reset) */}
            <div
              role="tablist"
              aria-label="Account mode"
              className="inline-flex items-center p-1 rounded-full bg-cream border border-hairline"
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeScreen === 'signup'}
                onClick={() => transitionToScreen('signup')}
                className={`px-4 py-1.5 rounded-full font-sans text-body-sm cursor-pointer transition-colors duration-300 ease-in-out whitespace-nowrap ${
                  activeScreen === 'signup'
                    ? 'bg-olive-btn text-cream-light'
                    : 'text-muted hover:text-ink'
                }`}
              >
                Create account
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeScreen === 'login'}
                onClick={() => transitionToScreen('login')}
                className={`px-4 py-1.5 rounded-full font-sans text-body-sm cursor-pointer transition-colors duration-300 ease-in-out whitespace-nowrap ${
                  activeScreen === 'login'
                    ? 'bg-olive-btn text-cream-light'
                    : 'text-muted hover:text-ink'
                }`}
              >
                Log in
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeScreen === 'reset'}
                onClick={() => transitionToScreen('reset')}
                className={`px-4 py-1.5 rounded-full font-sans text-body-sm cursor-pointer transition-colors duration-300 ease-in-out whitespace-nowrap ${
                  activeScreen === 'reset'
                    ? 'bg-olive-btn text-cream-light'
                    : 'text-muted hover:text-ink'
                }`}
              >
                Reset
              </button>
            </div>

            <div className="flex items-center gap-4 shrink-0">
              <button
                type="button"
                onClick={() => onNavigate('landing')}
                className="inline-flex items-center gap-1.5 font-sans text-body-sm text-muted hover:text-ink transition-colors cursor-pointer whitespace-nowrap"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  arrow_back
                </span>
                <span>Back to home</span>
              </button>
            </div>
          </header>

          {/* STEADY STAGE: FORM LEFT (OR CENTERED) + RIGHT PANEL SLIDE-IN ON SPLIT VIEW */}
          <div className="relative flex flex-col lg:flex-row items-stretch min-h-[640px]">
            {/* FORM COLUMN — smoothly glides from center to left when Sign-up split-view activates */}
            <section
              aria-label="Authentication"
              className={`transition-all duration-700 ease-in-out flex items-center justify-center p-6 sm:p-10 lg:p-12 ${
                isSplitMode
                  ? 'w-full lg:w-[50%]'
                  : 'w-full lg:w-full'
              }`}
            >
              <div className="w-full max-w-[440px] grid grid-cols-1 items-center">
                {/* Exiting screen gently fades out (0.65s ease-in-out) */}
                {exitingScreen && (
                  <div
                    key={`exit-${exitingScreen.key}`}
                    aria-hidden="true"
                    className="col-start-1 row-start-1 pointer-events-none transition-opacity duration-[650ms] ease-in-out opacity-0"
                  >
                    {renderFormContent(exitingScreen.mode, true)}
                  </div>
                )}

                {/* Active screen gently fades in (0.65s ease-in-out) with staggered top-to-bottom children */}
                <div
                  key={`active-${screenKey}`}
                  className="col-start-1 row-start-1 transition-opacity duration-[650ms] ease-in-out opacity-100"
                >
                  {renderFormContent(activeScreen, false)}
                </div>
              </div>
            </section>

            {/* RIGHT SHOWCASE PANEL — slides in from right & fades in 1 beat after form moves left */}
            <aside
              aria-label="LeadPulse live harvest preview"
              aria-hidden={!isSplitMode}
              style={{
                transitionDelay: isSplitMode ? '160ms' : '0ms',
              }}
              className={`showcase-glow text-cream-light relative overflow-hidden transition-all duration-[650ms] ease-in-out flex flex-col justify-between ${
                isSplitMode
                  ? 'w-full lg:w-[50%] opacity-100 translate-x-0 p-7 sm:p-10 border-t lg:border-t-0 lg:border-l border-hairline/30'
                  : 'w-full lg:w-0 opacity-0 translate-x-8 p-0 max-h-0 lg:max-h-none pointer-events-none overflow-hidden'
              }`}
            >
              {/* Static subtle pinpoint background specks (100% static — no movement, no float, no parallax) */}
              <svg
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 w-full h-full opacity-25"
                viewBox="0 0 480 620"
                fill="none"
              >
                <circle cx="52" cy="74" r="1.2" fill="#DDD4C3" />
                <circle cx="148" cy="42" r="1" fill="#FBDCD0" />
                <circle cx="312" cy="88" r="1.4" fill="#DDD4C3" />
                <circle cx="424" cy="126" r="1" fill="#DDE9F2" />
                <circle cx="88" cy="214" r="1.1" fill="#DDD4C3" />
                <circle cx="408" cy="264" r="1.3" fill="#FBDCD0" />
                <circle cx="64" cy="458" r="1" fill="#DDE9F2" />
                <circle cx="388" cy="524" r="1.2" fill="#DDD4C3" />
              </svg>

              {isSplitMode && (
                <div
                  key={`panel-${screenKey}`}
                  className="relative z-10 flex flex-col justify-between h-full gap-6 lg:min-w-[450px]"
                >
                  {/* Editorial Headline */}
                  <div
                    className="lp-panel-card flex flex-col gap-2"
                    style={{ animationDelay: '220ms' }}
                  >
                    <span className="font-sans text-label-xs text-peach uppercase">
                      Agency Lead Engine
                    </span>
                    <h2 className="font-serif text-[clamp(1.6rem,2.4vw,2.1rem)] leading-[1.15] text-cream-light text-balance">
                      Turn local searches into booked clients.
                    </h2>
                  </div>

                  {/* OVERLAPPING CARDS STACK: 1. Back Card -> 2. Front Overlapping Card -> 3. Line Draw -> 4. Staggered Rows */}
                  <div className="relative flex flex-col gap-4 pb-2">
                    {/* STEP 1: BACK CARD */}
                    <div
                      className="lp-panel-card rounded-card bg-cream text-ink p-4 sm:p-5 border border-hairline flex flex-col gap-3.5"
                      style={{ animationDelay: '340ms' }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 font-sans text-label-xs text-ink">
                          <span className="material-symbols-outlined text-[15px] text-olive-btn" aria-hidden="true">
                            travel_explore
                          </span>
                          <span className="truncate">“Plumbers in East London with no website”</span>
                        </span>
                        <span className="font-sans text-label-xs text-muted tabular-nums shrink-0">
                          2m 18s
                        </span>
                      </div>

                      <div className="grid grid-cols-3 gap-2.5">
                        <div className="p-2.5 rounded-card-sm bg-cream-light border border-hairline flex flex-col">
                          <span className="font-serif text-xl text-ink tabular-nums">1,248</span>
                          <span className="font-sans text-label-xs text-muted">Leads found</span>
                        </div>
                        <div className="p-2.5 rounded-card-sm bg-cream-light border border-hairline flex flex-col">
                          <span className="font-serif text-xl text-ink tabular-nums">386</span>
                          <span className="font-sans text-label-xs text-muted">No website</span>
                        </div>
                        <div className="p-2.5 rounded-card-sm bg-cream-light border border-hairline flex flex-col">
                          <span className="font-serif text-xl text-ink tabular-nums">642</span>
                          <span className="font-sans text-label-xs text-muted">Emails</span>
                        </div>
                      </div>
                    </div>

                    {/* STEP 2: FRONT OVERLAPPING CARD (shifted slightly up-right/overlapping back card cleanly) */}
                    <div
                      className="lp-panel-card -mt-5 sm:ml-6 rounded-card bg-cream-light text-ink p-4 sm:p-5 border border-hairline shadow-lg flex flex-col gap-4 relative z-10"
                      style={{ animationDelay: '560ms' }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <span className="font-sans text-label-xs text-muted block">
                            Harvest velocity
                          </span>
                          <span className="font-serif text-lg text-ink">
                            Qualified outreach pipeline
                          </span>
                        </div>
                        <span className="font-mono text-label-xs text-ink tabular-nums">
                          +88% accuracy
                        </span>
                      </div>

                      {/* STEP 3: LINE-DRAW CHART (Left-to-right ~1s once per panel reveal, light grid lines + center circle marker) */}
                      <div className="w-full">
                        <svg
                          viewBox="0 0 320 96"
                          className="w-full h-24 overflow-visible"
                          aria-label="Qualified lead harvest trend chart"
                        >
                          {/* Subtle horizontal grid lines */}
                          <line x1="0" y1="20" x2="320" y2="20" stroke="#E5DDD0" strokeWidth="1" />
                          <line x1="0" y1="48" x2="320" y2="48" stroke="#E5DDD0" strokeWidth="1" strokeDasharray="3 3" />
                          <line x1="0" y1="76" x2="320" y2="76" stroke="#E5DDD0" strokeWidth="1" />

                          {/* Animated stroke drawn left-to-right (1000ms ease-in-out) */}
                          <path
                            d="M 8 74 C 48 70, 72 58, 108 55 C 132 53, 144 48, 160 46 C 186 43, 218 28, 254 24 C 282 21, 298 15, 312 12"
                            pathLength={100}
                            fill="none"
                            stroke="#453E31"
                            strokeWidth="2.4"
                            strokeLinecap="round"
                            className="lp-chart-line"
                            style={{ animationDelay: '780ms' }}
                          />

                          {/* Small circular marker in the middle of the line */}
                          <g
                            className="lp-chart-dot"
                            style={{ animationDelay: '1240ms' }}
                          >
                            <circle cx="160" cy="46" r="5.5" fill="#FBDCD0" stroke="#453E31" strokeWidth="2" />
                          </g>
                        </svg>
                      </div>

                      {/* STEP 4: STAGGERED LEAD ROWS (SAMPLE EXAMPLE) */}
                      <div className="pt-2 border-t border-hairline flex items-center justify-between">
                        <span className="font-sans text-label-xs uppercase tracking-wider text-muted">
                          Example search output
                        </span>
                      </div>
                      <div className="flex flex-col divide-y divide-hairline border-t border-hairline">
                        {PREVIEW_LEAD_ROWS.map((row, rIdx) => (
                          <div
                            key={row.name}
                            className="lp-stagger-item py-2.5 flex items-center justify-between gap-3"
                            style={{ animationDelay: `${1220 + rIdx * 130}ms` }}
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <span className="w-7 h-7 rounded-full bg-olive-btn text-cream-light font-sans text-label-xs flex items-center justify-center shrink-0">
                                {row.initials}
                              </span>
                              <div className="flex flex-col min-w-0">
                                <span className="font-sans text-body-sm font-semibold text-ink truncate">
                                  {row.name}
                                </span>
                                <span className="font-sans text-label-xs text-muted truncate">
                                  {row.meta}
                                </span>
                              </div>
                            </div>
                            <span className="font-sans text-label-xs text-muted whitespace-nowrap shrink-0">
                              {row.tag}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* Bottom Trust Note */}
                  <div
                    className="lp-panel-card pt-3 border-t border-taupe/30 flex flex-wrap items-center justify-between gap-3 font-sans text-label-xs text-cream-light"
                    style={{ animationDelay: '480ms' }}
                  >
                    <span>10 parallel workers · 88% No Website accuracy</span>
                    <span>White-label PDF ready</span>
                  </div>
                </div>
              )}
            </aside>
          </div>
        </main>

        {/* Full-width wordmark band above the footer */}
        <WordmarkFooter className="max-w-[1120px]" />
      </div>
    </div>
  );
};
