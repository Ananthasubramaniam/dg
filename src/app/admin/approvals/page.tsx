'use client';

import { useEffect, useState } from 'react';
import { Check, RefreshCw, X } from 'lucide-react';
import { adminApi, type AdminOrder, type PendingAction } from '../../../lib/admin-api';
import { shortDate } from '../../../lib/format';

export default function AdminApprovalsPage() {
  const [proposals, setProposals] = useState<PendingAction[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);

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
    void (async () => {
      try {
        const pending = await adminApi.proposals('pending');
        if (active) setProposals(pending);
      } catch (nextError) {
        if (active) setError(nextError instanceof Error ? nextError.message : 'Could not load proposals');
      } finally {
        if (active) setLoading(false);
      }
    })();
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
    const reason = window.prompt('Why are you rejecting this proposal?', 'Customer details need correction');
    if (reason === null) return;
    setBusyId(proposal.id);
    setError('');
    try {
      await adminApi.rejectProposal(proposal.id, reason);
      setProposals((current) => current.filter((item) => item.id !== proposal.id));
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
          <p>Agent proposals are drafts. Approval revalidates the catalogue, creates the order, and records who approved it.</p>
        </div>
        <button className="admin-btn secondary" onClick={load} type="button"><RefreshCw size={15} /> Refresh</button>
      </header>

      {error && <div className="admin-error" style={{ marginBottom: 12 }}>{error}</div>}
      {notice && <div className="admin-success" style={{ marginBottom: 12 }}>{notice}</div>}

      {loading ? (
        <div className="admin-card admin-empty">Loading proposals…</div>
      ) : proposals.length === 0 ? (
        <div className="admin-card admin-empty">No pending proposals. Paste a WhatsApp order into the Assistant to create one.</div>
      ) : (
        <div className="admin-grid-2" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))' }}>
          {proposals.map((proposal) => (
            <article className="admin-proposal" key={proposal.id}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start' }}>
                <div>
                  <span className="admin-eyebrow">Proposal #{proposal.id}</span>
                  <h2 style={{ fontSize: '1.2rem', marginTop: 2 }}>{proposal.agentName.replaceAll('_', ' ')}</h2>
                </div>
                <span className="admin-pill amber">{proposal.actionType.replaceAll('_', ' ')}</span>
              </div>
              <p style={{ fontSize: '0.9rem', lineHeight: 1.5 }}>{proposal.summary}</p>
              <p className="admin-muted">Created {shortDate(proposal.createdAt)}</p>
              <details>
                <summary className="admin-muted">Inspect structured payload</summary>
                <pre>{JSON.stringify(proposal.payload, null, 2)}</pre>
              </details>
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="admin-btn gold" type="button" disabled={busyId === proposal.id} onClick={() => approve(proposal)}>
                  <Check size={15} /> Approve and create order
                </button>
                <button className="admin-btn danger" type="button" disabled={busyId === proposal.id} onClick={() => reject(proposal)}>
                  <X size={15} /> Reject
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </>
  );
}
