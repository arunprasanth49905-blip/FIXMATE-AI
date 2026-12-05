import { AlertCircle, Eye, EyeOff, Loader2, Lock, Mail, ShieldCheck, User, UserPlus } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { ApiClientError, apiClient } from '../api/client';
import type { UserRead } from '../types/api';

interface AuthViewsProps {
  onAuthenticated: (user: UserRead) => void;
}

function getPasswordStrength(pw: string): { label: string; score: number } {
  if (!pw) return { label: 'Enter a password', score: 0 };
  let score = 0;
  if (pw.length >= 8) score += 1;
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) score += 1;
  if (/\d/.test(pw)) score += 1;
  if (/[^A-Za-z0-9]/.test(pw)) score += 1;
  const labels = ['Weak', 'Fair', 'Good', 'Strong', 'Very Strong'];
  return { label: labels[score] ?? 'Weak', score };
}

export function AuthViews({ onAuthenticated }: AuthViewsProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const strength = getPasswordStrength(password);

  const switchMode = (next: 'login' | 'register') => {
    setMode(next);
    setError(null);
    setInfoMsg(null);
    setPassword('');
    setConfirmPassword('');
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setInfoMsg(null);

    if (!email.trim() || !email.includes('@')) {
      setError('Please enter a valid email address.');
      return;
    }

    if (mode === 'register') {
      if (fullName.trim().length < 2) {
        setError('Full name must be at least 2 characters.');
        return;
      }
      if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
        setError('Password must be at least 8 characters and include letters and numbers.');
        return;
      }
      if (password !== confirmPassword) {
        setError('Password and confirmation password do not match.');
        return;
      }

      setSubmitting(true);
      try {
        await apiClient.register({
          full_name: fullName.trim(),
          email: email.trim(),
          password,
          confirm_password: confirmPassword,
        });
        setInfoMsg('Account created successfully. Please sign in with your credentials.');
        setMode('login');
        setPassword('');
        setConfirmPassword('');
      } catch (err) {
        setError(
          err instanceof ApiClientError
            ? err.message
            : 'Unable to complete registration. Please try again.'
        );
      } finally {
        setSubmitting(false);
      }
      return;
    }

    if (!password) {
      setError('Please enter your password.');
      return;
    }

    setSubmitting(true);
    try {
      const session = await apiClient.login({
        email: email.trim(),
        password,
        remember_me: rememberMe,
      });
      onAuthenticated(session.user);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : 'Invalid email or password.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-brand">
          <div className="brand-icon" aria-hidden="true">
            <ShieldCheck size={20} />
          </div>
          <div>
            <h1 className="auth-title">FIXMATE AI</h1>
            <p className="auth-subtitle">
              AI-Based Software Bug Detection &amp; Autonomous Code Repair
            </p>
          </div>
        </div>

        <h2 className="auth-heading">
          {mode === 'login' ? 'Sign in to your workspace' : 'Create a developer account'}
        </h2>
        <p className="auth-desc">
          {mode === 'login'
            ? 'Administrators and developers sign in with their registered credentials.'
            : 'Register a standard user account for personal code analysis and repairs.'}
        </p>

        {error && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{error}</span>
            </div>
          </div>
        )}

        {infoMsg && (
          <div className="alert alert-success" role="status">
            <div className="alert-body">
              <span>{infoMsg}</span>
            </div>
          </div>
        )}

        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
          {mode === 'register' && (
            <label className="auth-field">
              <span>Full Name</span>
              <div className="auth-input-wrap">
                <User size={15} />
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Rivera"
                  autoComplete="name"
                  required
                />
              </div>
            </label>
          )}

          <label className="auth-field">
            <span>Email Address</span>
            <div className="auth-input-wrap">
              <Mail size={15} />
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="developer@example.com"
                autoComplete="email"
                required
              />
            </div>
          </label>

          <label className="auth-field">
            <span>Password</span>
            <div className="auth-input-wrap">
              <Lock size={15} />
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                required
              />
              <button
                type="button"
                className="auth-eye-btn"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </label>

          {mode === 'register' && (
            <>
              <div className="auth-strength" aria-live="polite">
                <span>Password strength:</span>
                <strong>{strength.label}</strong>
              </div>
              <label className="auth-field">
                <span>Confirm Password</span>
                <div className="auth-input-wrap">
                  <Lock size={15} />
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter password"
                    autoComplete="new-password"
                    required
                  />
                </div>
              </label>
            </>
          )}

          {mode === 'login' && (
            <label className="auth-remember">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
              />
              <span>Keep me signed in on this browser</span>
            </label>
          )}

          <button type="submit" className="btn btn-primary auth-submit" disabled={submitting}>
            {submitting ? (
              <>
                <Loader2 size={15} className="spin" />
                <span>{mode === 'login' ? 'Signing in...' : 'Creating account...'}</span>
              </>
            ) : mode === 'login' ? (
              <span>Sign In</span>
            ) : (
              <>
                <UserPlus size={15} />
                <span>Create Account</span>
              </>
            )}
          </button>
        </form>

        <div className="auth-switch">
          {mode === 'login' ? (
            <>
              <span>Need a developer account?</span>
              <button
                type="button"
                className="btn-link"
                onClick={() => switchMode('register')}
              >
                Register
              </button>
            </>
          ) : (
            <>
              <span>Already have an account?</span>
              <button
                type="button"
                className="btn-link"
                onClick={() => switchMode('login')}
              >
                Back to Login
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
