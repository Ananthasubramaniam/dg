'use client';

import { useCallback, useEffect, useState } from 'react';
import {
  ArrowUpRight,
  BarChart3,
  Bot,
  CircleDollarSign,
  HelpCircle,
  Loader2,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import { adminApi, type AssistantReply, type BusinessInsights } from '../../../lib/admin-api';
import { inr, shortDate, statusClass } from '../../../lib/format';

const exampleQuestions = [
  'How much revenue have we collected and what is still outstanding?',
  'Which products are selling best?',
  'How many orders are waiting for confirmation?',
  'Give me a summary of the bakery right now.',
];

interface Answer {
  question: string;
  reply: AssistantReply;
  at: string;
}

export default function BusinessIntelligencePage() {
  const [insights, setInsights] = useState<BusinessInsights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [answers, setAnswers] = useState<Answer[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setInsights(await adminApi.insights());
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not load business insights');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    adminApi
      .insights()
      .then((data) => {
        if (active) setInsights(data);
      })
      .catch((nextError) => {
        if (active) {
          setError(nextError instanceof Error ? nextError.message : 'Could not load business insights');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const ask = async (text = question) => {
    const message = text.trim();
    if (!message || asking) return;
    setAsking(true);
    setError('');
    setQuestion('');
    try {
      const reply = await adminApi.chat(message, 'business');
      setAnswers((current) => [
        { question: message, reply, at: new Date().toISOString() },
        ...current,
      ]);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not ask the business agent');
    } finally {
      setAsking(false);
    }
  };

  const summary = insights?.summary;
  const dailyRevenue = insights?.dailyRevenue ?? [];
  const maxRevenue = Math.max(1, ...dailyRevenue.map((day) => day.bookedValue));
  const statusBreakdown = insights?.statusBreakdown ?? [];
  const maxStatus = Math.max(1, ...statusBreakdown.map((item) => item.count));
  const popular = insights?.popularProducts ?? [];
  const activity = insights?.businessActivity ?? [];

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Live bakery data</span>
          <h1>Business intelligence</h1>
          <p>
            Every figure is live. Ask a question and the business agent will narrate the same
            snapshot in plain language.
          </p>
        </div>
        <button className="admin-btn secondary" type="button" onClick={load} disabled={loading}>
          <RefreshCw size={15} /> {loading ? 'Refreshing…' : 'Refresh data'}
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

      <section className="admin-kpi-grid">
        <article className="admin-kpi">
          <div className="admin-kpi-icon chocolate"><BarChart3 size={18} /></div>
          <span className="admin-kpi-label">Total orders</span>
          <strong className="admin-kpi-value">{summary?.totalOrders ?? '—'}</strong>
          <span className="admin-kpi-hint">Non-cancelled orders</span>
        </article>
        <article className="admin-kpi">
          <div className="admin-kpi-icon green"><CircleDollarSign size={18} /></div>
          <span className="admin-kpi-label">Revenue collected</span>
          <strong className="admin-kpi-value">{inr(summary?.collectedRevenue ?? 0)}</strong>
          <span className="admin-kpi-hint">Payments marked paid</span>
        </article>
        <article className="admin-kpi">
          <div className="admin-kpi-icon amber"><TrendingUp size={18} /></div>
          <span className="admin-kpi-label">Outstanding</span>
          <strong className="admin-kpi-value">{inr(summary?.outstanding ?? 0)}</strong>
          <span className="admin-kpi-hint">Balance still to collect</span>
        </article>
        <article className="admin-kpi">
          <div className="admin-kpi-icon blue"><Bot size={18} /></div>
          <span className="admin-kpi-label">Pending approvals</span>
          <strong className="admin-kpi-value">{summary?.pendingApprovals ?? '—'}</strong>
          <span className="admin-kpi-hint">Proposals awaiting a human</span>
        </article>
      </section>

      <div className="admin-dashboard-grid">
        <section className="admin-card admin-span-2">
          <div className="admin-card-header">
            <div>
              <h2>Ask the business agent</h2>
              <p className="admin-card-subtitle">
                Answers use the live figures shown on this page. No revenue is invented.
              </p>
            </div>
            <span className="admin-pill">
              <Sparkles size={12} /> grounded
            </span>
          </div>
          <div className="admin-card-body">
            <div className="insight-examples">
              {exampleQuestions.map((item) => (
                <button key={item} type="button" onClick={() => ask(item)} disabled={asking}>
                  <HelpCircle size={13} /> {item}
                </button>
              ))}
            </div>
            <form
              className="insight-ask"
              onSubmit={(event) => {
                event.preventDefault();
                void ask();
              }}
            >
              <input
                className="admin-input"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Ask about revenue, orders, products, or outstanding payments…"
              />
              <button className="admin-btn gold" type="submit" disabled={asking || !question.trim()}>
                {asking ? <Loader2 size={15} className="spin" /> : <ArrowUpRight size={15} />}
                {asking ? 'Reading live data…' : 'Ask'}
              </button>
            </form>

            {answers.length === 0 ? (
              <div className="admin-empty-state compact">
                <BarChart3 size={24} />
                <strong>Ask your first question</strong>
                <span>Pick an example above or type your own. The answer will cite live data.</span>
              </div>
            ) : (
              <div className="insight-answers">
                {answers.map((answer) => (
                  <article key={`${answer.at}-${answer.question}`} className="insight-answer">
                    <div className="insight-answer-head">
                      <strong>{answer.question}</strong>
                      <span>
                        {answer.reply.data?.model?.includes('gemini')
                          ? 'Gemini narration'
                          : 'Grounded summary'}{' '}
                        · {shortDate(answer.at)}
                      </span>
                    </div>
                    <p>{answer.reply.message}</p>
                  </article>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>Last 7 days</h2>
              <p className="admin-card-subtitle">Booked value by order date.</p>
            </div>
          </div>
          <div className="admin-card-body">
            {dailyRevenue.length === 0 ? (
              <div className="admin-empty">No orders in this period.</div>
            ) : (
              <div className="admin-bar-chart" role="img" aria-label="Booked value over the last seven days">
                {dailyRevenue.map((day) => (
                  <div className="admin-bar" key={day.date}>
                    <div className="admin-bar-value">{day.bookedValue ? inr(day.bookedValue) : '—'}</div>
                    <div className="admin-bar-track">
                      <div
                        className="admin-bar-fill"
                        style={{ height: `${Math.max(4, (day.bookedValue / maxRevenue) * 100)}%` }}
                        title={`${day.orders} order(s)`}
                      />
                    </div>
                    <div className="admin-bar-label">
                      {new Intl.DateTimeFormat('en-IN', { weekday: 'short' }).format(new Date(day.date))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>Popular products</h2>
              <p className="admin-card-subtitle">From real order lines.</p>
            </div>
          </div>
          {popular.length === 0 ? (
            <div className="admin-empty">No product sales yet.</div>
          ) : (
            <ol className="admin-rank-list">
              {popular.map((product, index) => (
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
              <h2>Order pipeline</h2>
              <p className="admin-card-subtitle">Live status distribution.</p>
            </div>
          </div>
          <div className="admin-card-body admin-status-list">
            {statusBreakdown.length === 0 ? (
              <div className="admin-empty">No orders yet.</div>
            ) : (
              statusBreakdown.map((item) => (
                <div className="admin-status-row" key={item.status}>
                  <div>
                    <span className={`admin-pill ${statusClass(item.status)}`}>
                      {item.status.replaceAll('_', ' ')}
                    </span>
                    <strong>{item.count}</strong>
                  </div>
                  <div className="admin-status-track">
                    <span style={{ width: `${(item.count / maxStatus) * 100}%` }} />
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>Business activity</h2>
              <p className="admin-card-subtitle">Real order events and pending proposals.</p>
            </div>
          </div>
          {activity.length === 0 ? (
            <div className="admin-empty">No activity recorded yet.</div>
          ) : (
            <ol className="admin-timeline">
              {activity.slice(0, 6).map((item) => (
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
      </div>
    </>
  );
}
