'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { ArrowRight, BadgeCheck, ClipboardList, Package, RefreshCw } from 'lucide-react';
import { adminApi, type AdminOrder, type DashboardSummary } from '../../lib/admin-api';
import { shortDate, statusClass } from '../../lib/format';

export default function AdminDashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [orders, setOrders] = useState<AdminOrder[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    setError('');
    Promise.all([adminApi.summary(), adminApi.orders()])
      .then(([nextSummary, nextOrders]) => {
        setSummary(nextSummary);
        setOrders(nextOrders.orders.slice(0, 6));
      })
      .catch((nextError) => setError(nextError instanceof Error ? nextError.message : 'Could not load dashboard'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [nextSummary, nextOrders] = await Promise.all([adminApi.summary(), adminApi.orders()]);
        if (!active) return;
        setSummary(nextSummary);
        setOrders(nextOrders.orders.slice(0, 6));
      } catch (nextError) {
        if (active) setError(nextError instanceof Error ? nextError.message : 'Could not load dashboard');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Today at a glance</span>
          <h1>Dashboard</h1>
          <p>Live figures from the database. Booked value and collected revenue are shown separately.</p>
        </div>
        <button type="button" className="admin-btn secondary" onClick={load} disabled={loading}>
          <RefreshCw size={15} /> Refresh
        </button>
      </header>

      {error && <div className="admin-error" style={{ marginBottom: 16 }}>{error}</div>}

      <section className="admin-stats">
        <div className="admin-stat">
          <span className="admin-stat-label">Today&apos;s orders</span>
          <span className="admin-stat-value">{summary?.todayOrders ?? '—'}</span>
          <span className="admin-stat-hint">Created today, excluding cancellations</span>
        </div>
        <div className="admin-stat">
          <span className="admin-stat-label">Need confirmation</span>
          <span className="admin-stat-value">{summary?.pendingConfirmation ?? '—'}</span>
          <span className="admin-stat-hint">Pending owner review</span>
        </div>
        <div className="admin-stat">
          <span className="admin-stat-label">Upcoming deliveries</span>
          <span className="admin-stat-value">{summary?.upcomingDeliveries ?? '—'}</span>
          <span className="admin-stat-hint">Scheduled from now onward</span>
        </div>
        <div className="admin-stat">
          <span className="admin-stat-label">Booked value</span>
          <span className="admin-stat-value">₹{summary?.bookedValue ?? 0}</span>
          <span className="admin-stat-hint">Not the same as collected revenue</span>
        </div>
        <div className="admin-stat">
          <span className="admin-stat-label">Collected revenue</span>
          <span className="admin-stat-value">₹{summary?.collectedRevenue ?? 0}</span>
          <span className="admin-stat-hint">Only payments marked paid</span>
        </div>
        <div className="admin-stat">
          <span className="admin-stat-label">Pending approvals</span>
          <span className="admin-stat-value">{summary?.pendingApprovals ?? '—'}</span>
          <span className="admin-stat-hint">Agent proposals awaiting a human</span>
        </div>
      </section>

      <div className="admin-grid-2">
        <section className="admin-card">
          <div className="admin-card-header">
            <h2>Recent orders</h2>
            <Link href="/admin/orders" className="admin-btn secondary">
              All orders <ArrowRight size={14} />
            </Link>
          </div>
          {orders.length === 0 ? (
            <div className="admin-empty">
              No orders yet. Paste a WhatsApp message into the assistant to create the first proposal.
            </div>
          ) : (
            <div className="admin-table-wrap" style={{ border: 0, borderRadius: 0 }}>
              <table className="admin-table" style={{ minWidth: 620 }}>
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Customer</th>
                    <th>Status</th>
                    <th>Total</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((order) => (
                    <tr key={order.id}>
                      <td><strong>{order.orderNumber}</strong></td>
                      <td>{order.customer.name}</td>
                      <td><span className={`admin-pill ${statusClass(order.status)}`}>{order.status.replaceAll('_', ' ')}</span></td>
                      <td>₹{order.total}</td>
                      <td className="admin-muted">{shortDate(order.createdAt)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="admin-card">
          <div className="admin-card-header"><h2>Next actions</h2></div>
          <div className="admin-card-body" style={{ display: 'grid', gap: 10 }}>
            <Link href="/admin/products" className="admin-btn secondary" style={{ justifyContent: 'space-between' }}>
              <span><Package size={15} style={{ verticalAlign: 'middle', marginRight: 7 }} />Update catalogue</span>
              <ArrowRight size={14} />
            </Link>
            <Link href="/admin/orders" className="admin-btn secondary" style={{ justifyContent: 'space-between' }}>
              <span><ClipboardList size={15} style={{ verticalAlign: 'middle', marginRight: 7 }} />Manage orders</span>
              <ArrowRight size={14} />
            </Link>
            <Link href="/admin/approvals" className="admin-btn secondary" style={{ justifyContent: 'space-between' }}>
              <span><BadgeCheck size={15} style={{ verticalAlign: 'middle', marginRight: 7 }} />Review {summary?.pendingApprovals ?? 0} proposal(s)</span>
              <ArrowRight size={14} />
            </Link>
            <div className="admin-muted" style={{ marginTop: 8, lineHeight: 1.55 }}>
              The AI never confirms an order or records a payment. It can only create a proposal for your approval.
            </div>
          </div>
        </section>
      </div>
    </>
  );
}
