'use client';

import { useEffect, useState } from 'react';
import { Check, Loader2, MapPin, Phone, RefreshCw, X } from 'lucide-react';
import { adminApi, type AdminOrder, type PendingAction } from '../../../lib/admin-api';
import { inr, shortDate, statusClass } from '../../../lib/format';

export default function AdminApprovalsPage() {
  const [proposals, setProposals] = useState<PendingAction[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  const load = () => {
    setLoading(true);
    setError('');
    adminApi
      .proposals('pending')
      .then(setProposals)
      .catch((nextError) => setError(nextError instanceof Error ? nextError.message : 'Could not load proposals'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    let active = true;
    adminApi
      .proposals('pending')
      .then((pending) => {
        if (active) setProposals(pending);
      })
      .catch((nextError) => {
        if (active) {
          setError(nextError instanceof Error ? nextError.message : 'Could not load proposals');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const approve = async (proposal: PendingAction) => {
    setBusyId(proposal.id);
    setError('');
    try {
      const order: AdminOrder = await adminApi.approveProposal(proposal.id);
      setProposals((current) => current.filter((item) => item.id !== proposal.id));
      setNotice(`Proposal #${proposal.id} approved as ${order.orderNumber}.`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not approve proposal');
    } finally {
      setBusyId(null);
    }
  };

  const reject = async (proposal: PendingAction) => {
    const reason = rejectReason.trim();
    if (!reason) {
      setError('Add a short reason before rejecting the proposal.');
      return;
    }
    setBusyId(proposal.id);
    setError('');
    try {
      await adminApi.rejectProposal(proposal.id, reason);
      setProposals((current) => current.filter((item) => item.id !== proposal.id));
      setRejectingId(null);
      setRejectReason('');
      setNotice(`Proposal #${proposal.id} rejected.`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not reject proposal');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Human in the loop</span>
          <h1>Approvals</h1>
          <p>
            Agent proposals are drafts. Approval revalidates the catalogue, creates the order, and
            records who approved it. Nothing becomes a confirmed order without you.
          </p>
        </div>
        <button className="admin-btn secondary" onClick={load} type="button" disabled={loading}>
          <RefreshCw size={15} /> {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>

      {error && (
        <div className="admin-error admin-banner">
          {error}
          <button type="button" className="admin-link-btn" onClick={() => setError('')}>
            Dismiss
          </button>
        </div>
      )}
      {notice && <div className="admin-success admin-banner">{notice}</div>}

      {loading ? (
        <div className="admin-card admin-empty">Loading proposals…</div>
      ) : proposals.length === 0 ? (
        <div className="admin-card admin-empty-state">
          <Check size={26} />
          <strong>All caught up</strong>
          <span>
            No pending proposals. Paste a customer message into the order agent to prepare the next
            one.
          </span>
        </div>
      ) : (
        <div className="approval-grid">
          {proposals.map((proposal) => {
            const busy = busyId === proposal.id;
            const rejecting = rejectingId === proposal.id;
            return (
              <article className="admin-card approval-card" key={proposal.id}>
                <div className="admin-card-header">
                  <div>
                    <span className="admin-eyebrow">Proposal #{proposal.id}</span>
                    <h2>{proposal.customerName ?? 'Agent proposal'}</h2>
                  </div>
                  <span className="admin-pill amber">
                    {proposal.actionType.replaceAll('_', ' ')}
                  </span>
                </div>

                <div className="admin-card-body approval-body">
                  <p className="approval-summary">{proposal.summary}</p>

                  <div className="approval-meta-grid">
                    <div>
                      <small>Customer</small>
                      <strong>{proposal.customerName ?? '—'}</strong>
                    </div>
                    <div>
                      <small>Phone</small>
                      <span>
                        <Phone size={12} /> {proposal.customerPhone ?? '—'}
                      </span>
                    </div>
                    <div>
                      <small>Fulfilment</small>
                      <span>{proposal.deliveryType ?? '—'}</span>
                    </div>
                    <div>
                      <small>Delivery</small>
                      <span>
                        <MapPin size={12} />{' '}
                        {proposal.deliveryDate ? shortDate(proposal.deliveryDate) : 'Not set'}
                      </span>
                    </div>
                  </div>

                  {(proposal.items ?? []).length > 0 && (
                    <div className="agent-proposal-lines">
                      {(proposal.items ?? []).map((line, index) => (
                        <div className="agent-proposal-line" key={`${line.name}-${index}`}>
                          <div>
                            <strong>{line.name}</strong>
                            <span>
                              {line.quantity} × {inr(line.unitPrice)}
                              {line.unit ? ` / ${line.unit}` : ''}
                              {line.customizations ? ` · ${line.customizations}` : ''}
                            </span>
                          </div>
                          <strong>{inr(line.lineTotal)}</strong>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="agent-proposal-total">
                    <span>Total</span>
                    <strong>{inr(proposal.total ?? 0)}</strong>
                  </div>

                  <div className="approval-foot">
                    <span className={`admin-pill ${statusClass(proposal.status)}`}>
                      {proposal.status}
                    </span>
                    <span className="admin-muted">Created {shortDate(proposal.createdAt)}</span>
                  </div>

                  {rejecting ? (
                    <div className="approval-reject">
                      <label className="admin-field">
                        Why are you rejecting this proposal?
                        <textarea
                          className="admin-textarea"
                          rows={2}
                          value={rejectReason}
                          onChange={(event) => setRejectReason(event.target.value)}
                          placeholder="Customer details need correction"
                        />
                      </label>
                      <div className="approval-reject-actions">
                        <button
                          className="admin-btn danger"
                          type="button"
                          disabled={busy}
                          onClick={() => reject(proposal)}
                        >
                          {busy ? <Loader2 size={15} className="spin" /> : <X size={15} />}
                          {busy ? 'Rejecting…' : 'Confirm reject'}
                        </button>
                        <button
                          className="admin-btn secondary"
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setRejectingId(null);
                            setRejectReason('');
                          }}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="approval-actions">
                      <button
                        className="admin-btn gold"
                        type="button"
                        disabled={busy}
                        onClick={() => approve(proposal)}
                      >
                        {busy ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
                        {busy ? 'Approving…' : 'Approve and create order'}
                      </button>
                      <button
                        className="admin-btn danger"
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setRejectingId(proposal.id);
                          setRejectReason('');
                          setError('');
                        }}
                      >
                        <X size={15} /> Reject
                      </button>
                    </div>
                  )}

                  <details className="approval-payload">
                    <summary>Inspect stored payload</summary>
                    <pre>{JSON.stringify(proposal.payload, null, 2)}</pre>
                  </details>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}
