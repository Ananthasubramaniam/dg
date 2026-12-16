'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  BadgeCheck,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  Circle,
  Clock3,
  Database,
  Loader2,
  MessageSquareText,
  Plus,
  Send,
  Sparkles,
  Wrench,
} from 'lucide-react';
import {
  adminApi,
  type AgentToolCall,
  type AssistantReply,
  type PendingAction,
} from '../../../lib/admin-api';
import { inr, shortDate, statusClass } from '../../../lib/format';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  proposalId?: number | null;
  agent?: string | null;
  model?: string | null;
  intent?: string | null;
  toolCalls?: AgentToolCall[];
}

interface LastTurn {
  intent?: string | null;
  model?: string | null;
  toolCalls: AgentToolCall[];
  latencyMs?: number;
  missingFields: string[];
  draft: Record<string, unknown>;
  summary?: Record<string, unknown> | null;
  disclaimer?: string | null;
  proposalId?: number | null;
}

const STORAGE_KEY = 'dg.assistant.conversationId';

const samples = [
  'I need two chocolate truffle cakes for tomorrow.',
  'Hi my name is Asha. Phone 9876543210. 2 x Traditional Black Forest for pickup tomorrow.',
  'Show me this week’s revenue, outstanding payments, and pending approvals.',
];

const greeting: Message = {
  role: 'assistant',
  content:
    'Tell me what the customer wants in plain language. I can ask follow-up questions, check the live catalogue, and prepare a pending proposal — but I will never confirm an order without your approval.',
  agent: 'order_agent',
  model: 'ready',
  toolCalls: [],
};

const fieldLabels: Record<string, string> = {
  customer_name: 'Customer name',
  customer_phone: 'Phone number',
  items: 'Products',
  delivery_type: 'Pickup or delivery',
  delivery_address: 'Delivery address',
};

function modelLabel(model?: string | null): string {
  if (!model) return 'Agent';
  if (model.includes('gemini')) return 'Gemini function calling';
  if (model === 'deterministic-template') return 'Template generator';
  if (model === 'deterministic-fallback') return 'Deterministic tools';
  return model;
}

function resultPreview(call: AgentToolCall): string | null {
  if (call.result === undefined || call.result === null) return null;
  try {
    return JSON.stringify(call.result, null, 2);
  } catch {
    return String(call.result);
  }
}

export default function OrderAgentPage() {
  const [mode, setMode] = useState('orders');
  const [conversationId, setConversationId] = useState<string | undefined>();
  const [messages, setMessages] = useState<Message[]>([greeting]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [restoring, setRestoring] = useState(true);
  const [proposal, setProposal] = useState<PendingAction | null>(null);
  const [proposalLoading, setProposalLoading] = useState(false);
  const [approvedOrder, setApprovedOrder] = useState<string | null>(null);
  const [approving, setApproving] = useState(false);
  const [lastTurn, setLastTurn] = useState<LastTurn | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const scrollToBottom = () => {
    window.requestAnimationFrame(() => {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
    });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, busy]);

  const loadProposal = useCallback(async (id: number) => {
    setProposalLoading(true);
    try {
      setProposal(await adminApi.proposal(id));
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not load the proposal');
    } finally {
      setProposalLoading(false);
    }
  }, []);

  useEffect(() => {
    const stored = typeof window !== 'undefined' ? window.localStorage.getItem(STORAGE_KEY) : null;
    let active = true;
    if (!stored) {
      // Defer so the effect does not synchronously trigger a second render.
      Promise.resolve().then(() => {
        if (active) setRestoring(false);
      });
      return () => {
        active = false;
      };
    }

    void (async () => {
      try {
        const conversation = await adminApi.conversation(stored);
        if (!active) return;
        setConversationId(conversation.conversationId);
        const restored = conversation.messages.map((message) => ({
          role: message.role,
          content: message.content,
          proposalId: message.role === 'assistant' ? conversation.proposalId : undefined,
          agent: message.agent,
          model: message.model,
          intent: message.intent,
          toolCalls: message.toolCalls ?? [],
        }));
        setMessages(restored.length ? restored : [greeting]);
        const lastAssistant = [...restored].reverse().find((message) => message.role === 'assistant');
        if (lastAssistant) {
          setLastTurn({
            intent: lastAssistant.intent,
            model: lastAssistant.model,
            toolCalls: lastAssistant.toolCalls ?? [],
            missingFields: conversation.missingFields,
            draft: conversation.draft,
            proposalId: conversation.proposalId,
          });
        }
        if (conversation.proposalId) {
          await loadProposal(conversation.proposalId);
        }
      } catch (err) {
        // Only clear the stored ID when the backend confirms it no longer exists.
        const status = (err as { status?: number } | null)?.status;
        if (active && status === 404) {
          window.localStorage.removeItem(STORAGE_KEY);
        }
      } finally {
        if (active) setRestoring(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadProposal]);

  const startNewConversation = () => {
    window.localStorage.removeItem(STORAGE_KEY);
    setConversationId(undefined);
    setMessages([greeting]);
    setLastTurn(null);
    setProposal(null);
    setApprovedOrder(null);
    setError('');
    setNotice('');
    setInput('');
  };

  const send = async (text = input) => {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    setApprovedOrder(null);
    setMessages((current) => [...current, { role: 'user', content: message }]);
    setInput('');
    try {
      const reply: AssistantReply = await adminApi.chat(message, mode, conversationId);
      setConversationId(reply.conversation_id);
      window.localStorage.setItem(STORAGE_KEY, reply.conversation_id);
      const data = reply.data ?? {};
      setMessages((current) => [
        ...current,
        {
          role: 'assistant',
          content: reply.message,
          proposalId: reply.proposal_id,
          agent: reply.agent,
          model: data.model,
          intent: data.intent,
          toolCalls: data.tool_calls ?? [],
        },
      ]);
      setLastTurn({
        intent: data.intent,
        model: data.model,
        toolCalls: data.tool_calls ?? [],
        latencyMs: data.latencyMs,
        missingFields: data.missingFields ?? [],
        draft: data.draft ?? {},
        summary: data.summary ?? null,
        disclaimer: data.disclaimer ?? null,
        proposalId: reply.proposal_id,
      });
      if (reply.proposal_id) {
        await loadProposal(reply.proposal_id);
      } else {
        setProposal(null);
      }
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not reach the agent');
    } finally {
      setBusy(false);
    }
  };

  const approve = async () => {
    if (!proposal || proposal.status !== 'pending' || approving) return;
    setApproving(true);
    setError('');
    try {
      const order = await adminApi.approveProposal(proposal.id);
      setProposal({ ...proposal, status: 'approved' });
      setApprovedOrder(order.orderNumber);
      setNotice(`Proposal #${proposal.id} approved and created as ${order.orderNumber}.`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not approve the proposal');
    } finally {
      setApproving(false);
    }
  };

  const missingFields = lastTurn?.missingFields ?? [];
  const toolCalls = lastTurn?.toolCalls ?? [];
  const draft = lastTurn?.draft ?? {};
  const draftItems = Array.isArray(draft.items) ? (draft.items as Array<Record<string, unknown>>) : [];
  const draftCustomer = typeof draft.customer_name === 'string' ? draft.customer_name : '';
  const draftPhone = typeof draft.customer_phone === 'string' ? draft.customer_phone : '';
  const draftDelivery = typeof draft.delivery_type === 'string' ? draft.delivery_type : '';
  const draftDate = typeof draft.delivery_date === 'string' ? draft.delivery_date : '';

  const activitySummary = useMemo(() => {
    if (!lastTurn) return 'No agent turn yet';
    if (proposal?.status === 'pending') return 'Proposal awaiting owner approval';
    if (proposal?.status === 'approved') return 'Proposal approved by owner';
    if (missingFields.length) return `Waiting for ${missingFields.length} detail(s)`;
    if (toolCalls.length) return `${toolCalls.length} tool call(s) completed`;
    return 'Response completed without tool calls';
  }, [lastTurn, missingFields.length, proposal, toolCalls.length]);

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Grounded tools · human approval</span>
          <h1>Order agent</h1>
          <p>
            Enter an order in natural language. The agent can inspect the catalogue, update its
            working memory, and prepare a proposal — the owner always confirms the order.
          </p>
        </div>
        <div className="admin-header-actions">
          <select
            className="admin-select"
            value={mode}
            onChange={(event) => setMode(event.target.value)}
            aria-label="Agent route"
          >
            <option value="orders">Orders</option>
            <option value="auto">Auto route</option>
            <option value="business">Business</option>
            <option value="marketing">Marketing</option>
          </select>
          <button className="admin-btn secondary" type="button" onClick={startNewConversation}>
            <Plus size={15} /> New conversation
          </button>
        </div>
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

      <div className="agent-workspace">
        <section className="admin-card agent-conversation">
          <div className="admin-card-header">
            <div>
              <h2>
                <MessageSquareText size={16} /> Conversation
              </h2>
              <p className="admin-card-subtitle">
                Multi-turn intake. Short replies such as “tomorrow” or “1 kg” stay in context.
              </p>
            </div>
            <span className={`admin-pill ${busy ? 'amber' : 'green'}`}>
              {busy ? <Loader2 size={12} className="spin" /> : <Circle size={8} />}
              {busy ? 'working' : 'ready'}
            </span>
          </div>
          <div className="agent-chat">
            <div className="agent-chat-messages" ref={scrollRef}>
              {restoring ? (
                <div className="admin-message assistant">Restoring conversation…</div>
              ) : (
                messages.map((message, index) => (
                  <div
                    key={`${message.role}-${index}`}
                    className={`admin-message ${message.role}`}
                  >
                    <div className="admin-message-role">
                      {message.role === 'user' ? 'Owner' : 'Order agent'}
                    </div>
                    <div className="admin-message-content">{message.content}</div>
                    {message.proposalId && (
                      <div className={`admin-message-proposal ${message.role === 'user' ? 'light' : ''}`}>
                        <BadgeCheck size={13} /> Proposal #{message.proposalId} prepared for approval
                      </div>
                    )}
                  </div>
                ))
              )}
              {busy && (
                <div className="admin-message assistant agent-working">
                  <span className="agent-thinking-dots" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                  Reading the request and running tools…
                </div>
              )}
            </div>

            {messages.length === 1 && !busy && !restoring && (
              <div className="agent-samples">
                <span>Try an example</span>
                {samples.map((sample) => (
                  <button key={sample} type="button" onClick={() => send(sample)}>
                    <Sparkles size={13} /> {sample}
                  </button>
                ))}
              </div>
            )}

            <form
              className="agent-composer"
              onSubmit={(event) => {
                event.preventDefault();
                void send();
              }}
            >
              <textarea
                className="admin-textarea"
                value={input}
                onChange={(event) => setInput(event.target.value)}
                placeholder="Type the customer's order or a question…"
                rows={3}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    void send();
                  }
                }}
              />
              <div className="agent-composer-footer">
                <span>Enter to send · Shift + Enter for a new line</span>
                <button className="admin-btn gold" type="submit" disabled={busy || !input.trim()}>
                  <Send size={15} /> Send
                </button>
              </div>
            </form>
          </div>
        </section>

        <div className="agent-side">
          <section className="admin-card">
            <div className="admin-card-header">
              <div>
                <h2>
                  <Wrench size={16} /> Agent activity
                </h2>
                <p className="admin-card-subtitle">Actual tool calls from the latest turn.</p>
              </div>
              <span className="admin-pill">{activitySummary}</span>
            </div>
            <div className="admin-card-body agent-activity">
              {!lastTurn ? (
                <div className="admin-empty-state compact">
                  <Bot size={24} />
                  <strong>No activity yet</strong>
                  <span>Send a message to see the real tool calls and results.</span>
                </div>
              ) : (
                <>
                  <div className="agent-run-meta">
                    <span>
                      <Bot size={13} /> {modelLabel(lastTurn.model)}
                    </span>
                    {lastTurn.latencyMs !== undefined && (
                      <span>
                        <Clock3 size={13} /> {lastTurn.latencyMs} ms
                      </span>
                    )}
                    {lastTurn.intent && (
                      <span>
                        <Sparkles size={13} /> {lastTurn.intent.replaceAll('_', ' ')}
                      </span>
                    )}
                  </div>

                  {toolCalls.length === 0 ? (
                    <div className="agent-step-note">
                      <AlertCircle size={14} />
                      No tool calls were needed for this turn.
                    </div>
                  ) : (
                    <ol className="agent-step-list">
                      {toolCalls.map((call, index) => {
                        const raw = resultPreview(call);
                        return (
                          <li className={`agent-step ${call.status === 'error' ? 'failed' : ''}`} key={`${call.name}-${index}`}>
                            <span className={`agent-step-marker ${call.status === 'error' ? 'error' : 'success'}`}>
                              {call.status === 'error' ? <AlertCircle size={13} /> : <Check size={13} />}
                            </span>
                            <div className="agent-step-body">
                              <div className="agent-step-title">
                                <strong>{call.label ?? call.name}</strong>
                                <span className={`admin-pill ${call.status === 'error' ? 'red' : 'green'}`}>
                                  {call.status ?? 'success'}
                                </span>
                                {call.durationMs !== undefined && (
                                  <small>{call.durationMs} ms</small>
                                )}
                              </div>
                              <p>{call.description ?? call.name.replaceAll('_', ' ')}</p>
                              {call.summary && <div className="agent-step-result">{call.summary}</div>}
                              {raw && (
                                <details className="agent-step-details">
                                  <summary>
                                    <ChevronDown size={12} /> Inspect result
                                  </summary>
                                  <pre>{raw}</pre>
                                </details>
                              )}
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  )}

                  {(draftCustomer || draftPhone || draftItems.length > 0 || missingFields.length > 0) && (
                    <div className="agent-memory">
                      <div className="agent-memory-header">
                        <Database size={14} />
                        <strong>Working memory</strong>
                      </div>
                      <div className="agent-memory-grid">
                        {draftCustomer && (
                          <span>
                            <small>Customer</small>
                            {draftCustomer}
                          </span>
                        )}
                        {draftPhone && (
                          <span>
                            <small>Phone</small>
                            {draftPhone}
                          </span>
                        )}
                        {draftDelivery && (
                          <span>
                            <small>Fulfilment</small>
                            {draftDelivery}
                          </span>
                        )}
                        {draftDate && (
                          <span>
                            <small>Delivery date</small>
                            {shortDate(draftDate)}
                          </span>
                        )}
                        {draftItems.length > 0 && (
                          <span>
                            <small>Items</small>
                            {draftItems.length} line{draftItems.length === 1 ? '' : 's'} in draft
                          </span>
                        )}
                      </div>
                      {missingFields.length > 0 && (
                        <div className="agent-missing">
                          <span>Still needed</span>
                          {missingFields.map((field) => (
                            <span className="admin-pill amber" key={field}>
                              {fieldLabels[field] ?? field.replaceAll('_', ' ')}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <div className={`agent-gate ${proposal?.status === 'pending' ? 'waiting' : proposal?.status === 'approved' ? 'done' : ''}`}>
                    <BadgeCheck size={16} />
                    <div>
                      <strong>Human approval checkpoint</strong>
                      <p>
                        {proposal?.status === 'pending'
                          ? 'A proposal is ready. The agent will not confirm it.'
                          : proposal?.status === 'approved'
                            ? 'Approved by the owner. The order is now confirmed.'
                            : missingFields.length
                              ? 'The agent is collecting the missing details first.'
                              : 'No proposal is waiting for approval.'}
                      </p>
                    </div>
                  </div>

                </>
              )}
            </div>
          </section>

          <section className="admin-card agent-proposal-card">
            <div className="admin-card-header">
              <div>
                <h2>
                  <BadgeCheck size={16} /> Order proposal
                </h2>
                <p className="admin-card-subtitle">Only the owner can approve this draft.</p>
              </div>
              {proposal && (
                <span className={`admin-pill ${statusClass(proposal.status)}`}>{proposal.status}</span>
              )}
            </div>
            <div className="admin-card-body agent-proposal">
              {proposalLoading ? (
                <div className="admin-empty">Loading proposal…</div>
              ) : approvedOrder ? (
                <div className="agent-approved">
                  <CheckCircle2 size={28} />
                  <strong>Order confirmed</strong>
                  <span>{approvedOrder}</span>
                  <Link href="/admin/orders" className="admin-btn secondary">
                    Open orders <ArrowRight size={14} />
                  </Link>
                </div>
              ) : !proposal ? (
                <div className="admin-empty-state compact">
                  <BadgeCheck size={24} />
                  <strong>No proposal yet</strong>
                  <span>
                    {missingFields.length
                      ? `The agent is waiting for: ${missingFields
                          .map((field) => fieldLabels[field] ?? field.replaceAll('_', ' '))
                          .join(', ')}.`
                      : 'A proposal appears here once the draft has all required details.'}
                  </span>
                </div>
              ) : (
                <>
                  <div className="agent-proposal-customer">
                    <div>
                      <small>Customer</small>
                      <strong>{proposal.customerName ?? '—'}</strong>
                    </div>
                    <div>
                      <small>Phone</small>
                      <span>{proposal.customerPhone ?? '—'}</span>
                    </div>
                  </div>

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

                  <div className="agent-proposal-total">
                    <span>Total</span>
                    <strong>{inr(proposal.total ?? 0)}</strong>
                  </div>

                  <dl className="agent-proposal-meta">
                    <div>
                      <dt>Delivery</dt>
                      <dd>{proposal.deliveryType ?? '—'}</dd>
                    </div>
                    <div>
                      <dt>Date</dt>
                      <dd>{proposal.deliveryDate ? shortDate(proposal.deliveryDate) : 'Not set'}</dd>
                    </div>
                    {proposal.deliveryAddress && (
                      <div>
                        <dt>Address</dt>
                        <dd>{proposal.deliveryAddress}</dd>
                      </div>
                    )}
                    {proposal.notes && (
                      <div>
                        <dt>Notes</dt>
                        <dd>{proposal.notes}</dd>
                      </div>
                    )}
                  </dl>

                  {proposal.status === 'pending' ? (
                    <div className="agent-approval-actions">
                      <button className="admin-btn gold" type="button" onClick={approve} disabled={approving}>
                        {approving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
                        {approving ? 'Approving…' : 'Approve and create order'}
                      </button>
                      <Link href="/admin/approvals" className="admin-btn secondary">
                        Review in approvals <ArrowRight size={14} />
                      </Link>
                      <p className="admin-note">
                        Approval revalidates catalogue prices and records who approved the order.
                      </p>
                    </div>
                  ) : (
                    <div className="agent-approved inline">
                      <CheckCircle2 size={18} />
                      <span>This proposal has been {proposal.status}.</span>
                    </div>
                  )}
                </>
              )}
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
