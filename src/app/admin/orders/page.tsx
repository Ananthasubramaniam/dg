'use client';

import { useEffect, useRef, useState } from 'react';
import { RefreshCw, Search } from 'lucide-react';
import { adminApi, type AdminOrder } from '../../../lib/admin-api';
import { shortDate, statusClass } from '../../../lib/format';

const STATUSES = [
  'draft',
  'pending_confirmation',
  'confirmed',
  'in_production',
  'ready',
  'out_for_delivery',
  'delivered',
  'cancelled',
];

// Mirrors ALLOWED_TRANSITIONS in backend/app/services/orders.py.
const ORDER_TRANSITIONS: Record<string, string[]> = {
  draft: ['pending_confirmation', 'cancelled'],
  pending_confirmation: ['confirmed', 'cancelled', 'draft'],
  confirmed: ['in_production', 'cancelled'],
  in_production: ['ready', 'cancelled'],
  ready: ['out_for_delivery', 'delivered', 'cancelled'],
  out_for_delivery: ['delivered', 'cancelled'],
  delivered: [],
  cancelled: [],
};

function statusOptions(current: string): string[] {
  const allowed = ORDER_TRANSITIONS[current] ?? [];
  return [current, ...allowed.filter((item) => item !== current)];
}

export default function AdminOrdersPage() {
  const [orders, setOrders] = useState<AdminOrder[]>([]);
  const [status, setStatus] = useState('');
  const [q, setQ] = useState('');
  const [selected, setSelected] = useState<AdminOrder | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [paymentAmount, setPaymentAmount] = useState('');
  const [paymentMethod, setPaymentMethod] = useState('upi');
  const filtersRef = useRef({ status, q });

  const load = () => {
    setLoading(true);
    setError('');
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    if (q.trim()) params.set('q', q.trim());
    const query = params.toString() ? `?${params.toString()}` : '';
    adminApi
      .orders(query)
      .then((data) => setOrders(data.orders))
      .catch((nextError) => setError(nextError instanceof Error ? nextError.message : 'Could not load orders'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    let active = true;
    const { status: initialStatus, q: initialQuery } = filtersRef.current;
    const params = new URLSearchParams();
    if (initialStatus) params.set('status', initialStatus);
    if (initialQuery.trim()) params.set('q', initialQuery.trim());
    const query = params.toString() ? `?${params.toString()}` : '';
    void (async () => {
      try {
        const data = await adminApi.orders(query);
        if (active) setOrders(data.orders);
      } catch (nextError) {
        if (active) setError(nextError instanceof Error ? nextError.message : 'Could not load orders');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const selectOrder = async (id: number) => {
    try {
      setSelected(await adminApi.order(id));
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not load order');
    }
  };

  const changeStatus = async (order: AdminOrder, nextStatus: string) => {
    setError('');
    try {
      const updated = await adminApi.updateOrderStatus(order.id, nextStatus);
      setOrders((current) => current.map((row) => (row.id === order.id ? updated : row)));
      if (selected?.id === order.id) setSelected(updated);
      setNotice(`${order.orderNumber} moved to ${nextStatus.replaceAll('_', ' ')}`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not update status');
    }
  };

  const addPayment = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selected || !paymentAmount) return;
    try {
      await adminApi.addPayment(selected.id, {
        amount: Number(paymentAmount),
        method: paymentMethod,
        status: 'paid',
      });
      setPaymentAmount('');
      const refreshed = await adminApi.order(selected.id);
      setSelected(refreshed);
      setOrders((current) => current.map((row) => (row.id === refreshed.id ? refreshed : row)));
      setNotice(`Payment recorded for ${refreshed.orderNumber}`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not record payment');
    }
  };

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Operations</span>
          <h1>Orders</h1>
          <p>Only the owner can confirm an order or record a payment. Every change is stored in the order timeline.</p>
        </div>
        <button className="admin-btn secondary" onClick={load} type="button"><RefreshCw size={15} /> Refresh</button>
      </header>

      {error && <div className="admin-error" style={{ marginBottom: 12 }}>{error}</div>}
      {notice && <div className="admin-success" style={{ marginBottom: 12 }}>{notice}</div>}

      <div className="admin-toolbar">
        <div style={{ position: 'relative' }}>
          <Search size={15} style={{ position: 'absolute', left: 10, top: 11, color: 'var(--color-text-muted)' }} />
          <input className="admin-input" style={{ paddingLeft: 32, minWidth: 230 }} placeholder="Order, customer, phone" value={q} onChange={(event) => setQ(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') load(); }} />
        </div>
        <select className="admin-select" value={status} onChange={(event) => { setStatus(event.target.value); }}>
          <option value="">All statuses</option>
          {STATUSES.map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}
        </select>
        <button className="admin-btn secondary" onClick={load} type="button">Filter</button>
        <span className="admin-muted">{orders.length} order(s)</span>
      </div>

      <div className="admin-grid-2">
        <div className="admin-table-wrap">
          <table className="admin-table" style={{ minWidth: 760 }}>
            <thead>
              <tr>
                <th>Order</th>
                <th>Customer</th>
                <th>Status</th>
                <th>Total</th>
                <th>Paid</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr key={order.id} onClick={() => selectOrder(order.id)} style={{ cursor: 'pointer' }}>
                  <td><strong>{order.orderNumber}</strong><div className="admin-muted">{order.source}</div></td>
                  <td>{order.customer.name}<div className="admin-muted">{order.customer.phone}</div></td>
                  <td><span className={`admin-pill ${statusClass(order.status)}`}>{order.status.replaceAll('_', ' ')}</span></td>
                  <td>₹{order.total}</td>
                  <td>₹{order.paidAmount}<div className="admin-muted">Balance ₹{order.balance}</div></td>
                  <td className="admin-muted">{shortDate(order.createdAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!loading && orders.length === 0 && <div className="admin-empty">No orders found.</div>}
          {loading && <div className="admin-empty">Loading orders…</div>}
        </div>

        <aside className="admin-card" style={{ alignSelf: 'start' }}>
          <div className="admin-card-header"><h2>{selected ? selected.orderNumber : 'Order detail'}</h2></div>
          <div className="admin-card-body" style={{ display: 'grid', gap: 12 }}>
            {!selected ? (
              <p className="admin-muted">Select an order to see items, payments, and status transitions.</p>
            ) : (
              <>
                <div>
                  <strong>{selected.customer.name}</strong>
                  <div className="admin-muted">{selected.customer.phone}</div>
                  <div className="admin-muted">{selected.deliveryType} · {selected.deliveryDate ? shortDate(selected.deliveryDate) : 'No date set'}</div>
                </div>
                <div>
                  {selected.items.map((item) => (
                    <div key={item.id} style={{ display: 'flex', justifyContent: 'space-between', gap: 10, padding: '5px 0', borderBottom: '1px solid #f0e7da', fontSize: '0.84rem' }}>
                      <span>{item.quantity} × {item.name}</span>
                      <strong>₹{item.lineTotal}</strong>
                    </div>
                  ))}
                </div>
                <div className="admin-muted" style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>Total</span><strong>₹{selected.total}</strong>
                </div>
                <div className="admin-muted" style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>Balance</span><strong>₹{selected.balance}</strong>
                </div>
                <label className="admin-field">
                  Order status
                  <select className="admin-select" value={selected.status} disabled={statusOptions(selected.status).length <= 1} onChange={(event) => changeStatus(selected, event.target.value)}>
                    {statusOptions(selected.status).map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}
                  </select>
                </label>
                {selected.rawIntakeText && (
                  <details>
                    <summary className="admin-muted">Original message</summary>
                    <pre style={{ whiteSpace: 'pre-wrap', fontSize: '0.74rem', marginTop: 8 }}>{selected.rawIntakeText}</pre>
                  </details>
                )}
                <form onSubmit={addPayment} style={{ display: 'grid', gap: 8, borderTop: '1px solid #f0e7da', paddingTop: 12 }}>
                  <strong style={{ fontSize: '0.82rem' }}>Record a payment</strong>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <input className="admin-input" type="number" min="1" placeholder="Amount ₹" value={paymentAmount} onChange={(event) => setPaymentAmount(event.target.value)} style={{ width: 110 }} />
                    <select className="admin-select" value={paymentMethod} onChange={(event) => setPaymentMethod(event.target.value)}>
                      <option value="upi">UPI</option>
                      <option value="cash">Cash</option>
                      <option value="card">Card</option>
                      <option value="bank_transfer">Bank</option>
                    </select>
                  </div>
                  <button className="admin-btn gold" type="submit" disabled={!paymentAmount}>Add payment</button>
                </form>
              </>
            )}
          </div>
        </aside>
      </div>
    </>
  );
}
