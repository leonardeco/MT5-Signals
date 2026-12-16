import React, { useEffect, useRef, useState } from 'react';
import { LogOut } from 'lucide-react';
import { BrandMark } from './BrandMark';

// Estructura común de la app publicada y del panel local: barra superior con la marca, una pestaña por tarea y el
// usuario. En el celular las pestañas pasan abajo, al alcance del pulgar, y arriba solo queda lo imprescindible.

export interface NavItem { id: string; label: string; icon: React.ReactNode }

interface ShellProps {
  tabs: NavItem[];
  current: string;
  onChange: (id: string) => void;
  /** Estado en una frase corta, a la derecha de la barra (p. ej. «PC en línea»). */
  status?: React.ReactNode;
  user?: { email: string; role: 'admin' | 'viewer' } | null;
  onLogout?: () => void;
  wide?: boolean;
  children: React.ReactNode;
}

export const AppShell: React.FC<ShellProps> = ({ tabs, current, onChange, status, user, onLogout, wide, children }) => {
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => { if (!menuRef.current?.contains(e.target as Node)) setMenu(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenu(false); };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', esc); };
  }, [menu]);

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand"><BrandMark size={28} /><span>MT5 Señales</span></div>
        <nav className="nav-top" aria-label="Secciones">
          {tabs.map((t) => (
            <button key={t.id} className={t.id === current ? 'active' : ''} aria-current={t.id === current ? 'page' : undefined} onClick={() => onChange(t.id)}>
              {t.label}
            </button>
          ))}
        </nav>
        <div className="topbar-spacer" />
        <div className="topbar-end">
          {status}
          {user && (
            <div className="user-menu" ref={menuRef}>
              <button className="user-menu-btn" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
                <span className="user-avatar">{user.email.charAt(0).toUpperCase()}</span>
                <span className="label">{user.email}</span>
              </button>
              {menu && (
                <div className="menu-pop" role="menu">
                  <div className="who">
                    <b>{user.email}</b>
                    <span className="faint">{user.role === 'admin' ? 'Administrador: puede pausar el bot' : 'Solo lectura'}</span>
                  </div>
                  <button role="menuitem" onClick={() => { setMenu(false); onLogout?.(); }}><LogOut size={16} /> Cerrar sesión</button>
                </div>
              )}
            </div>
          )}
        </div>
      </header>

      <main className={`page ${wide ? 'page-wide' : ''}`}>{children}</main>

      <nav className="nav-bottom" aria-label="Secciones">
        {tabs.map((t) => (
          <button key={t.id} className={t.id === current ? 'active' : ''} aria-current={t.id === current ? 'page' : undefined} onClick={() => onChange(t.id)}>
            {t.icon}
            {t.label}
          </button>
        ))}
      </nav>
    </div>
  );
};
