'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import {
  ArrowRight,
  BadgeCheck,
  CircleDollarSign,
  ClipboardList,
  Clock3,
  PackageCheck,
  RefreshCw,
  ShoppingBag,
  TrendingUp,
} from 'lucide-react';
import { adminApi, type AdminOrder, type DashboardOverview } from '../../lib/admin-api';
import { inr, shortDate, statusClass } from '../../lib/format';

const KPI_ICONS = {
  orders: ShoppingBag,
  revenue: CircleDollarSign,
  pending: Clock3,
  completed: PackageCheck,
};

export default function AdminDashboardPage() {
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setOverview(await adminApi.overview());
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not load dashboard');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    adminApi
      .overview()
      .then((data) => {
        if (active) setOverview(data);
      })
      .catch((nextError) => {
        if (active) {
          setError(nextError instanceof Error ? nextError.message : 'Could not load dashboard');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const summary = overview?.summary;
  const recentOrders = overview?.recentOrders ?? [];
  const popularProducts = summary?.popularProducts ?? [];
  const activity = overview?.businessActivity ?? [];

  const kpis = [
    {
      key: 'orders',
      label: 'Total orders',
      value: summary?.totalOrders ?? 0,
      hint: 'All non-cancelled orders',
      icon: KPI_ICONS.orders,
      tone: 'chocolate',
    },
    {
      key: 'revenue',
      label: 'Revenue collected',
      value: inr(summary?.collectedRevenue ?? 0),
      hint: 'Only payments marked paid',
      icon: KPI_ICONS.revenue,
      tone: 'green',
    },
    {
      key: 'pending',
      label: 'Pending orders',
      value: summary?.pendingConfirmation ?? 0,
      hint: 'Waiting for owner confirmation',
      icon: KPI_ICONS.pending,
      tone: 'amber',
    },
    {
      key: 'completed',
      label: 'Completed orders',
      value: summary?.completedOrders ?? 0,
      hint: 'Delivered successfully',
      icon: KPI_ICONS.completed,
      tone: 'blue',
    },
  ];

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Owner workspace</span>
          <h1>Dashboard</h1>
          <p>
            Live bakery performance. Booked value and collected revenue are shown as separate
            figures.
          </p>
        </div>
        <div className="admin-header-actions">
          <Link href="/admin/assistant" className="admin-btn gold">
            <TrendingUp size={15} /> Open order agent
          </Link>
          <button type="button" className="admin-btn secondary" onClick={load} disabled={loading}>
            <RefreshCw size={15} /> {loading ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </header>

      {error && (
        <div className="admin-error admin-banner">
          {error}
          <button type="button" className="admin-link-btn" onClick={load}>
            Try again
          </button>
        </div>
      )}

      <section className="admin-kpi-grid" aria-label="Business summary">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <article className="admin-kpi" key={kpi.key}>
              <div className={`admin-kpi-icon ${kpi.tone}`}>
                <Icon size={18} />
              </div>
              <span className="admin-kpi-label">{kpi.label}</span>
              <strong className="admin-kpi-value">{loading && !summary ? '—' : kpi.value}</strong>
              <span className="admin-kpi-hint">{kpi.hint}</span>
            </article>
          );
        })}
      </section>

      <section className="admin-substats" aria-label="Secondary metrics">
        <div>
          <span>Booked value</span>
          <strong>{inr(summary?.bookedValue ?? 0)}</strong>
          <small>Order value before payments</small>
        </div>
        <div>
          <span>Outstanding</span>
          <strong>{inr(summary?.outstanding ?? 0)}</strong>
          <small>Balance across active orders</small>
        </div>
        <div>
          <span>Today&apos;s orders</span>
          <strong>{summary?.todayOrders ?? 0}</strong>
          <small>Created today in India time</small>
        </div>
        <div>
          <span>Awaiting approval</span>
          <strong>{summary?.pendingApprovals ?? 0}</strong>
          <small>Agent proposals needing a human</small>
        </div>
      </section>

      <div className="admin-dashboard-grid">
        <section className="admin-card admin-span-2">
          <div className="admin-card-header">
            <div>
              <h2>Recent orders</h2>
              <p className="admin-card-subtitle">Newest orders across every channel.</p>
            </div>
            <Link href="/admin/orders" className="admin-btn secondary">
              All orders <ArrowRight size={14} />
            </Link>
          </div>
          {loading && !overview ? (
            <div className="admin-empty">Loading orders…</div>
          ) : recentOrders.length === 0 ? (
            <div className="admin-empty-state">
              <ClipboardList size={26} />
              <strong>No orders yet</strong>
              <span>
                Paste a WhatsApp message into the order agent to prepare the first proposal.
              </span>
              <Link href="/admin/assistant" className="admin-btn gold">
                Create a proposal
              </Link>
            </div>
          ) : (
            <div className="admin-table-wrap admin-flush">
              <table className="admin-table">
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
                  {recentOrders.map((order: AdminOrder) => (
                    <tr key={order.id}>
                      <td>
                        <strong>{order.orderNumber}</strong>
                        <div className="admin-muted">{order.source}</div>
                      </td>
                      <td>
                        {order.customer.name}
                        <div className="admin-muted">{order.customer.phone}</div>
                      </td>
                      <td>
                        <span className={`admin-pill ${statusClass(order.status)}`}>
                          {order.status.replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td>{inr(order.total)}</td>
                      <td className="admin-muted">{shortDate(order.createdAt)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>Popular products</h2>
              <p className="admin-card-subtitle">Ranked by booked revenue.</p>
            </div>
            <Link href="/admin/products" className="admin-icon-link" aria-label="Open products">
              <ArrowRight size={16} />
            </Link>
          </div>
          {popularProducts.length === 0 ? (
            <div className="admin-empty">
              Popular products appear once confirmed orders include catalogue items.
            </div>
          ) : (
            <ol className="admin-rank-list">
              {popularProducts.slice(0, 5).map((product, index) => (
                <li key={`${product.productId ?? product.name}-${index}`}>
                  <span className="admin-rank-index">{index + 1}</span>
                  <div className="admin-rank-body">
                    <strong>{product.name}</strong>
                    <span>
                      {product.quantity} sold · {inr(product.revenue)} booked
                    </span>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>Business activity</h2>
              <p className="admin-card-subtitle">Order events and proposals awaiting review.</p>
            </div>
          </div>
          {activity.length === 0 ? (
            <div className="admin-empty">No activity recorded yet.</div>
          ) : (
            <ol className="admin-timeline">
              {activity.slice(0, 7).map((item) => (
                <li key={item.id}>
                  <span className={`admin-timeline-dot ${item.kind === 'proposal_pending' ? 'amber' : ''}`} />
                  <div>
                    <strong>{item.title}</strong>
                    <span>{item.detail}</span>
                    <small>{shortDate(item.at)}</small>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </section>

        <section className="admin-card admin-span-2">
          <div className="admin-card-header">
            <div>
              <h2>Human-in-the-loop</h2>
              <p className="admin-card-subtitle">The agent prepares; the owner decides.</p>
            </div>
            <BadgeCheck size={18} />
          </div>
          <div className="admin-card-body admin-action-stack">
            <Link href="/admin/approvals" className="admin-action-row">
              <span className="admin-action-icon amber">
                <BadgeCheck size={16} />
              </span>
              <span>
                <strong>Review proposals</strong>
                <small>
                  {summary?.pendingApprovals ?? 0} pending approval
                  {(summary?.pendingApprovals ?? 0) === 1 ? '' : 's'}
                </small>
              </span>
              <ArrowRight size={15} />
            </Link>
            <Link href="/admin/orders" className="admin-action-row">
              <span className="admin-action-icon blue">
                <ClipboardList size={16} />
              </span>
              <span>
                <strong>Manage orders</strong>
                <small>Update status and record payments</small>
              </span>
              <ArrowRight size={15} />
            </Link>
            <Link href="/admin/intelligence" className="admin-action-row">
              <span className="admin-action-icon green">
                <TrendingUp size={16} />
              </span>
              <span>
                <strong>Business intelligence</strong>
                <small>Ask questions about live bakery data</small>
              </span>
              <ArrowRight size={15} />
            </Link>
            <p className="admin-note">
              The AI never confirms an order or records a payment. It can only prepare a proposal
              for your approval.
            </p>
          </div>
        </section>
      </div>
    </>
  );
}
