'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import {
  BadgeCheck,
  BarChart3,
  Bot,
  ClipboardList,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Package,
} from 'lucide-react';
import { adminApi, type AdminUser } from '../../lib/admin-api';
import './admin.css';

const navGroups = [
  {
    label: 'Workspace',
    items: [
      { href: '/admin', label: 'Dashboard', icon: LayoutDashboard },
      { href: '/admin/products', label: 'Products', icon: Package },
      { href: '/admin/orders', label: 'Orders', icon: ClipboardList },
      { href: '/admin/approvals', label: 'Approvals', icon: BadgeCheck },
    ],
  },
  {
    label: 'AI agents',
    items: [
      { href: '/admin/assistant', label: 'Order agent', icon: Bot },
      { href: '/admin/intelligence', label: 'Intelligence', icon: BarChart3 },
      { href: '/admin/marketing', label: 'Marketing', icon: Megaphone },
    ],
  },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<AdminUser | null>(null);
  const [checking, setChecking] = useState(true);
  const isLogin = pathname === '/admin/login';

  useEffect(() => {
    if (isLogin) return;
    let active = true;
    adminApi
      .me()
      .then((nextUser) => {
        if (active) setUser(nextUser);
      })
      .catch(() => {
        if (active) router.replace(`/admin/login?next=${encodeURIComponent(pathname)}`);
      })
      .finally(() => {
        if (active) setChecking(false);
      });
    return () => {
      active = false;
    };
  }, [isLogin, pathname, router]);

  if (isLogin) return <>{children}</>;

  if (checking || !user) {
    return (
      <div className="admin-loading">
        <span className="admin-loading-dot" />
        Checking your session…
      </div>
    );
  }

  const logout = async () => {
    try {
      await adminApi.logout();
    } finally {
      router.replace('/admin/login');
    }
  };

  return (
    <div className="admin-shell">
      <aside className="admin-sidebar">
        <Link href="/admin" className="admin-brand">
          <span className="admin-brand-mark">DG</span>
          <span>
            <strong>Dessert Groove</strong>
            <small>Owner workspace</small>
          </span>
        </Link>
        <nav className="admin-nav" aria-label="Owner workspace">
          {navGroups.map((group) => (
            <div className="admin-nav-group" key={group.label}>
              <span className="admin-nav-label">{group.label}</span>
              {group.items.map((item) => {
                const Icon = item.icon;
                const active =
                  item.href === '/admin' ? pathname === '/admin' : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={active ? 'active' : ''}
                    aria-current={active ? 'page' : undefined}
                  >
                    <Icon size={16} />
                    {item.label}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="admin-sidebar-footer">
          <div className="admin-user">
            <span className="admin-avatar">{user.name.slice(0, 1).toUpperCase()}</span>
            <span>
              <strong>{user.name}</strong>
              <small>{user.email}</small>
            </span>
          </div>
          <button type="button" className="admin-logout" onClick={logout}>
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </aside>
      <main className="admin-main">{children}</main>
    </div>
  );
}
