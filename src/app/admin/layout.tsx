'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import {
  BadgeCheck,
  ClipboardList,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  Package,
} from 'lucide-react';
import { adminApi, type AdminUser } from '../../lib/admin-api';
import './admin.css';

const navItems = [
  { href: '/admin', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/admin/products', label: 'Products', icon: Package },
  { href: '/admin/orders', label: 'Orders', icon: ClipboardList },
  { href: '/admin/approvals', label: 'Approvals', icon: BadgeCheck },
  { href: '/admin/assistant', label: 'Assistant', icon: MessageSquareText },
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
    return <div className="admin-loading">Checking your session…</div>;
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
        <div className="admin-brand">
          <span>Dessert Groove</span>
          <span>Owner workspace</span>
        </div>
        <nav className="admin-nav">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = item.href === '/admin' ? pathname === '/admin' : pathname.startsWith(item.href);
            return (
              <Link key={item.href} href={item.href} className={active ? 'active' : ''}>
                <Icon size={16} />
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="admin-sidebar-footer">
          <strong>{user.name}</strong>
          <span>{user.email}</span>
          <button type="button" className="admin-logout" onClick={logout}>
            <LogOut size={14} style={{ verticalAlign: 'middle', marginRight: 5 }} />
            Sign out
          </button>
        </div>
      </aside>
      <main className="admin-main">{children}</main>
    </div>
  );
}
