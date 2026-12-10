import React, { useState } from 'react';
import { Eye, EyeOff, Loader2, Lock, LogIn, Mail, ShieldCheck, User, UserPlus } from 'lucide-react';
import { BrandMark } from './BrandMark';
import { setViewToken } from '../api';
import type { CloudUser } from '../api';

interface AuthViewProps {
  onAuthenticated: (user: CloudUser) => void;
}

export const AuthView: React.FC<AuthViewProps> = ({ onAuthenticated }) => {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail || !cleanEmail.includes('@')) {
      setError('Escribe un correo electrónico válido.');
      return;
    }
    if (password.length < 6) {
      setError('La contraseña debe tener al menos 6 caracteres.');
      return;
    }
    if (mode === 'register' && password !== confirmPassword) {
      setError('Las contraseñas no coinciden.');
      return;
    }

    setLoading(true);
    try {
      const res = await fetch('/api/auth', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: mode,
          email: cleanEmail,
          password,
          ...(mode === 'register' ? { name: name.trim() } : {}),
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body.detail || `Error ${res.status}`);
      }
      if (!body.token || !body.user) {
        throw new Error('Respuesta incompleta del servidor');
      }
      setViewToken(body.token);
      onAuthenticated(body.user as CloudUser);
    } catch (err: any) {
      setError(err.message || 'No se pudo completar el acceso');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="glass-panel auth-card">
        <div className="auth-brand">
          <BrandMark size={46} />
          <div>
            <h1 className="auth-title">MT5 Señales · Bot Demo</h1>
            <p className="bot-muted">
              Trading algorítmico conectado a MetaTrader 5 · Motor Intradía (M15/M5) y H-B (D1)
            </p>
          </div>
        </div>

        <div className="bot-row bot-chips" style={{ justifyContent: 'center' }}>
          <span className="chip" style={{ color: '#10b981', borderColor: 'rgba(16,185,129,0.4)' }}>
            ● Cuenta Demo Operable
          </span>
          <span className="chip">L–V · 02:00 a 16:00 COL</span>
          <span className="chip"><ShieldCheck size={11} /> EA Guardián Activo</span>
        </div>

        <div className="bot-tabs auth-tabs" role="tablist">
          <button
            type="button"
            className={mode === 'login' ? 'active' : ''}
            onClick={() => { setMode('login'); setError(null); }}
          >
            <LogIn size={14} /> Iniciar sesión
          </button>
          <button
            type="button"
            className={mode === 'register' ? 'active' : ''}
            onClick={() => { setMode('register'); setError(null); }}
          >
            <UserPlus size={14} /> Crear cuenta
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === 'register' && (
            <label className="auth-field">
              <span>Nombre (opcional)</span>
              <div className="auth-input-wrap">
                <User size={15} className="auth-icon" />
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Tu nombre"
                  autoComplete="name"
                />
              </div>
            </label>
          )}

          <label className="auth-field">
            <span>Correo electrónico</span>
            <div className="auth-input-wrap">
              <Mail size={15} className="auth-icon" />
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="correo@ejemplo.com"
                autoComplete="email"
                spellCheck={false}
              />
            </div>
          </label>

          <label className="auth-field">
            <span>Contraseña</span>
            <div className="auth-input-wrap">
              <Lock size={15} className="auth-icon" />
              <input
                type={showPassword ? 'text' : 'password'}
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Mínimo 6 caracteres"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
              <button
                type="button"
                className="auth-eye"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? 'Ocultar contraseña' : 'Ver contraseña'}
                title={showPassword ? 'Ocultar contraseña' : 'Ver contraseña'}
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </label>

          {mode === 'register' && (
            <label className="auth-field">
              <span>Confirmar contraseña</span>
              <div className="auth-input-wrap">
                <Lock size={15} className="auth-icon" />
                <input
                  type={showConfirm ? 'text' : 'password'}
                  required
                  minLength={6}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Repite tu contraseña"
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  className="auth-eye"
                  onClick={() => setShowConfirm((v) => !v)}
                  aria-label={showConfirm ? 'Ocultar confirmación' : 'Ver confirmación'}
                  title={showConfirm ? 'Ocultar contraseña' : 'Ver contraseña'}
                >
                  {showConfirm ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>
          )}

          {error && (
            <div className="notice notice-bad" style={{ marginBottom: 0, padding: '10px 12px', fontSize: '0.78rem' }}>
              {error}
            </div>
          )}

          <button type="submit" className="auth-submit" disabled={loading}>
            {loading ? (
              <><Loader2 size={16} className="animate-spin" /> Procesando…</>
            ) : mode === 'login' ? (
              <><LogIn size={16} /> Entrar al panel Demo</>
            ) : (
              <><UserPlus size={16} /> Crear cuenta e ingresar</>
            )}
          </button>
        </form>

        <div className="bot-muted" style={{ textAlign: 'center' }}>
          {mode === 'login'
            ? '¿Primera vez aquí? Pulsa «Crear cuenta» para registrarte con tu correo.'
            : 'Las cuentas nuevas entran en modo visualización sobre la cuenta Demo en vivo.'}
        </div>
      </div>
    </div>
  );
};
