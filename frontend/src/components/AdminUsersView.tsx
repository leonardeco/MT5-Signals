import React, { useCallback, useEffect, useState } from 'react';
import {
  Ban, CheckCircle2, Eye, EyeOff, KeyRound, Loader2, Lock, Mail, RefreshCw, Shield, Trash2, Unlock, UserPlus, Users,
} from 'lucide-react';
import { getViewToken } from '../api';

interface ManagedUser {
  id: number;
  email: string;
  name: string;
  has_password: boolean;
  role: 'admin' | 'viewer';
  active: boolean;
  created_at: string;
  last_login_at: string | null;
}

interface AdminUsersViewProps {
  onMessage: (msg: string) => void;
  onUnauthorized: () => void;
}

const fmtDate = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString('es-CO', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'Nunca';

export const AdminUsersView: React.FC<AdminUsersViewProps> = ({ onMessage, onUnauthorized }) => {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [adminEmail, setAdminEmail] = useState('leonardecojt@gmail.com');
  const [regMode, setRegMode] = useState<'open' | 'closed'>('open');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  // Formulario para agregar o actualizar un correo
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [role, setRole] = useState<'viewer' | 'admin'>('viewer');

  const authHeaders = () => ({
    Authorization: `Bearer ${getViewToken()}`,
    'Content-Type': 'application/json',
  });

  const loadUsers = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/users', { cache: 'no-store', headers: { Authorization: `Bearer ${getViewToken()}` } });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
      setUsers(body.users || []);
      setRegMode(body.registration_mode === 'closed' ? 'closed' : 'open');
      if (body.admin_email) setAdminEmail(body.admin_email);
    } catch (err: any) {
      onMessage(`No se pudo cargar la lista de usuarios: ${err.message}`);
    } finally {
      setLoading(false);
    }
  }, [onMessage, onUnauthorized]);

  useEffect(() => {
    const first = setTimeout(loadUsers, 0);
    return () => clearTimeout(first);
  }, [loadUsers]);

  const handleAddOrUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail) return;
    if (password && password.length < 6) {
      onMessage('La contraseña debe tener al menos 6 caracteres (o déjala vacía para que el usuario la cree).');
      return;
    }
    setSaving(true);
    try {
      const res = await fetch('/api/users', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          email: cleanEmail,
          name: name.trim(),
          password,
          role,
          active: true,
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Error ${res.status}`);
      onMessage(
        password
          ? `✅ Usuario ${cleanEmail} guardado con contraseña lista para entrar.`
          : `✅ Correo ${cleanEmail} autorizado: ya puede definir su contraseña en «Crear cuenta».`
      );
      setEmail('');
      setName('');
      setPassword('');
      setRole('viewer');
      await loadUsers();
    } catch (err: any) {
      onMessage(`Error al guardar usuario: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleToggleActive = async (u: ManagedUser) => {
    try {
      const res = await fetch('/api/users', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ email: u.email, role: u.role, active: !u.active }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Error ${res.status}`);
      onMessage(u.active ? `⏸ Acceso bloqueado para ${u.email}` : `✅ Acceso activado para ${u.email}`);
      await loadUsers();
    } catch (err: any) {
      onMessage(`Error: ${err.message}`);
    }
  };

  const handleDelete = async (u: ManagedUser) => {
    if (!window.confirm(`¿Eliminar definitivamente el correo ${u.email}? Su sesión se cerrará al instante.`)) return;
    try {
      const res = await fetch(`/api/users?id=${u.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${getViewToken()}` },
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Error ${res.status}`);
      onMessage(`🗑️ Correo eliminado: ${u.email}`);
      await loadUsers();
    } catch (err: any) {
      onMessage(`No se pudo eliminar: ${err.message}`);
    }
  };

  const handleToggleRegMode = async () => {
    const next = regMode === 'open' ? 'closed' : 'open';
    try {
      const res = await fetch('/api/users', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ action: 'registration_mode', mode: next }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Error ${res.status}`);
      setRegMode(next);
      onMessage(
        next === 'closed'
          ? '🔒 Registro cerrado: solo pueden crear cuenta los correos que agregues aquí.'
          : '🟢 Registro abierto: cualquier visitante puede crear una cuenta de lectura.'
      );
    } catch (err: any) {
      onMessage(`Error al cambiar modo de registro: ${err.message}`);
    }
  };

  return (
    <div className="bot-view">
      <section className="glass-panel bot-card">
        <div className="bot-row" style={{ justifyContent: 'space-between' }}>
          <h2 className="bot-card-title">
            <UserPlus size={18} color="#D9B36B" />
            Agregar o actualizar correo
          </h2>
          <span className="chip" style={{ color: '#D9B36B', borderColor: 'rgba(217,179,107,0.4)' }}>
            <Shield size={11} /> Admin: {adminEmail}
          </span>
        </div>

        <div className="bot-muted">
          Puedes agregar un correo con contraseña lista o dejar la contraseña vacía para que esa persona la elija en «Crear cuenta».
          Si escribes un correo que ya existe, se actualiza su contraseña o rol.
        </div>

        <form onSubmit={handleAddOrUpdate} className="auth-form">
          <label className="auth-field">
            <span>Correo electrónico</span>
            <div className="auth-input-wrap">
              <Mail size={15} className="auth-icon" />
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="usuario@correo.com"
                spellCheck={false}
              />
            </div>
          </label>

          <label className="auth-field">
            <span>Nombre (opcional)</span>
            <div className="auth-input-wrap">
              <Users size={15} className="auth-icon" />
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Nombre o referencia"
              />
            </div>
          </label>

          <label className="auth-field">
            <span>Contraseña (opcional, mín. 6 caracteres)</span>
            <div className="auth-input-wrap">
              <KeyRound size={15} className="auth-icon" />
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Vacía = el usuario la define al registrarse"
                autoComplete="new-password"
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

          <label className="auth-field">
            <span>Permiso en la aplicación</span>
            <select
              className="admin-select"
              value={role}
              onChange={(e) => setRole(e.target.value as 'viewer' | 'admin')}
            >
              <option value="viewer">Lector Demo (solo ver bot, curva y señales)</option>
              <option value="admin">Administrador (puede pausar bot y gestionar correos)</option>
            </select>
          </label>

          <button type="submit" className="auth-submit" disabled={saving}>
            {saving ? <><Loader2 size={15} className="animate-spin" /> Guardando…</> : <><UserPlus size={15} /> Guardar correo</>}
          </button>
        </form>
      </section>

      <section className="glass-panel bot-card">
        <div className="bot-row" style={{ justifyContent: 'space-between' }}>
          <h2 className="bot-card-title">
            <Users size={18} color="#D9B36B" />
            Cuentas con acceso ({users.length})
          </h2>
          <div className="bot-row">
            <button type="button" className="btn-ghost" onClick={handleToggleRegMode} title="Controla quién puede registrarse desde la pantalla de inicio">
              {regMode === 'open' ? <><Unlock size={13} color="#5FCFA0" /> Registro abierto</> : <><Lock size={13} color="#F2A65A" /> Solo autorizados</>}
            </button>
            <button type="button" className="btn-ghost" onClick={loadUsers} disabled={loading} aria-label="Recargar usuarios">
              <RefreshCw size={14} className={loading ? 'animate-spin' : undefined} />
            </button>
          </div>
        </div>

        <div className="bot-muted">
          {regMode === 'open'
            ? 'Modo abierto: cualquiera puede crear una cuenta de solo lectura para ver la Demo, y desde aquí puedes bloquear o eliminar cualquier correo.'
            : 'Modo cerrado: nadie puede crear cuenta salvo los correos que hayas agregado previamente.'}
        </div>

        {loading && users.length === 0 ? (
          <div className="bot-muted"><Loader2 size={15} className="animate-spin" /> Cargando usuarios…</div>
        ) : users.length === 0 ? (
          <div className="bot-muted">Aún no hay usuarios registrados.</div>
        ) : (
          <div>
            {users.map((u) => {
              const isPrimaryAdmin = u.email === adminEmail;
              return (
                <div key={u.id} className="bot-item">
                  <div className="bot-row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                    <div style={{ minWidth: 0 }}>
                      <div className="bot-row">
                        <strong style={{ wordBreak: 'break-all' }}>{u.email}</strong>
                        <span
                          className="chip"
                          style={{
                            color: u.role === 'admin' ? '#D9B36B' : '#C7D2D7',
                            borderColor: u.role === 'admin' ? 'rgba(217,179,107,0.45)' : undefined,
                          }}
                        >
                          {u.role === 'admin' ? 'ADMIN' : 'LECTOR'}
                        </span>
                        <span
                          className="chip"
                          style={{
                            color: u.active ? '#5FCFA0' : '#F27A72',
                            borderColor: u.active ? 'rgba(95,207,160,0.4)' : 'rgba(242,122,114,0.4)',
                          }}
                        >
                          {u.active ? 'Activo' : 'Bloqueado'}
                        </span>
                      </div>
                      <div className="bot-muted" style={{ marginTop: 3 }}>
                        {u.name ? `${u.name} · ` : ''}
                        {u.has_password ? 'Contraseña activa' : 'Pendiente de crear contraseña'} · Último ingreso: {fmtDate(u.last_login_at)}
                      </div>
                    </div>

                    {!isPrimaryAdmin && (
                      <div className="bot-row" style={{ flexShrink: 0 }}>
                        <button
                          type="button"
                          className="btn-ghost"
                          onClick={() => handleToggleActive(u)}
                          title={u.active ? 'Bloquear acceso' : 'Reactivar acceso'}
                        >
                          {u.active ? <><Ban size={13} color="#F2A65A" /> Bloquear</> : <><CheckCircle2 size={13} color="#5FCFA0" /> Activar</>}
                        </button>
                        <button
                          type="button"
                          className="btn-ghost"
                          style={{ borderColor: 'rgba(242,122,114,0.4)', color: '#F8B4AE' }}
                          onClick={() => handleDelete(u)}
                          title="Eliminar correo y cerrar sus sesiones"
                        >
                          <Trash2 size={13} /> Eliminar
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
};
