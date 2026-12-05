'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { Bot, Plus, Send, Sparkles } from 'lucide-react';
import { adminApi, type AssistantReply } from '../../../lib/admin-api';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  proposalId?: number | null;
  agent?: string;
}

const STORAGE_KEY = 'dg.assistant.conversationId';
const samples = [
  'Hi my name is Asha. Phone 9876543210. 2 x Traditional Black Forest for pickup tomorrow.',
  'Show me this week’s revenue, outstanding payments, and pending approvals.',
  'Write an Instagram caption for our craft chocolate bars.',
];

const greeting: Message = {
  role: 'assistant',
  content:
    'Paste a WhatsApp order or ask about the business. I can create a pending proposal, but I cannot confirm an order or record a payment without you.',
  agent: 'orchestrator',
};

export default function AdminAssistantPage() {
  const [mode, setMode] = useState('auto');
  const [conversationId, setConversationId] = useState<string | undefined>();
  const [messages, setMessages] = useState<Message[]>([greeting]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [restoring, setRestoring] = useState(true);

  useEffect(() => {
    const stored = typeof window !== 'undefined' ? window.localStorage.getItem(STORAGE_KEY) : null;
    if (!stored) {
      setRestoring(false);
      return;
    }
    let active = true;
    void (async () => {
      try {
        const conversation = await adminApi.conversation(stored);
        if (!active) return;
        setConversationId(conversation.conversationId);
        setMessages(
          conversation.messages.length
            ? conversation.messages.map((message) => ({
                role: message.role,
                content: message.content,
                proposalId: message.role === 'assistant' ? conversation.proposalId : undefined,
              }))
            : [greeting],
        );
      } catch (err) {
        // Only clear the stored ID when the backend confirms it no longer exists.
        // Keep it for transient network/auth/server errors so the conversation can be retried.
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
  }, []);

  const startNewConversation = () => {
    window.localStorage.removeItem(STORAGE_KEY);
    setConversationId(undefined);
    setMessages([greeting]);
    setError('');
    setInput('');
  };

  const send = async (text = input) => {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError('');
    setMessages((current) => [...current, { role: 'user', content: message }]);
    setInput('');
    try {
      const reply: AssistantReply = await adminApi.chat(message, mode, conversationId);
      setConversationId(reply.conversation_id);
      window.localStorage.setItem(STORAGE_KEY, reply.conversation_id);
      setMessages((current) => [
        ...current,
        { role: 'assistant', content: reply.message, proposalId: reply.proposal_id, agent: reply.agent },
      ]);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not reach the assistant');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Grounded tools, human approval</span>
          <h1>Assistant</h1>
          <p>Order intake, live business questions, and marketing drafts. The agent can only use registered backend tools.</p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <button className="admin-btn secondary" type="button" onClick={startNewConversation}>
            <Plus size={15} /> New conversation
          </button>
          <select className="admin-select" value={mode} onChange={(event) => setMode(event.target.value)}>
            <option value="auto">Auto route</option>
            <option value="orders">Orders</option>
            <option value="business">Business</option>
            <option value="marketing">Marketing</option>
          </select>
        </div>
      </header>

      {error && <div className="admin-error" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="admin-grid-2">
        <section className="admin-card">
          <div className="admin-card-header">
            <h2>Conversation</h2>
            <span className="admin-pill"><Bot size={12} /> {busy ? 'thinking' : 'ready'}</span>
          </div>
          <div className="admin-card-body admin-chat">
            <div className="admin-chat-messages">
              {restoring ? (
                <div className="admin-message assistant">Restoring conversation…</div>
              ) : (
                messages.map((message, index) => (
                  <div key={`${message.role}-${index}`} className={`admin-message ${message.role}`}>
                    {message.content}
                    {message.proposalId && (
                      <div style={{ marginTop: 8 }}>
                        <Link href="/admin/approvals" className="admin-btn gold" style={{ textDecoration: 'none' }}>
                          Review proposal #{message.proposalId}
                        </Link>
                      </div>
                    )}
                    {message.agent && <div style={{ marginTop: 6, fontSize: '0.7rem', opacity: 0.62 }}>{message.agent}</div>}
                  </div>
                ))
              )}
            </div>
            <form className="admin-chat-form" onSubmit={(event) => { event.preventDefault(); send(); }}>
              <textarea
                className="admin-textarea"
                value={input}
                onChange={(event) => setInput(event.target.value)}
                placeholder="Paste a WhatsApp order or ask a business question…"
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    send();
                  }
                }}
              />
              <button className="admin-btn gold" type="submit" disabled={busy || !input.trim()}>
                <Send size={15} /> Send
              </button>
            </form>
          </div>
        </section>

        <aside className="admin-card" style={{ alignSelf: 'start' }}>
          <div className="admin-card-header"><h2><Sparkles size={15} style={{ verticalAlign: 'middle', marginRight: 5 }} />Try it</h2></div>
          <div className="admin-card-body" style={{ display: 'grid', gap: 9 }}>
            {samples.map((sample) => (
              <button key={sample} type="button" className="admin-btn secondary" style={{ textAlign: 'left', justifyContent: 'flex-start', lineHeight: 1.4 }} onClick={() => send(sample)}>
                {sample}
              </button>
            ))}
            <p className="admin-muted" style={{ marginTop: 6, lineHeight: 1.5 }}>
              Without a Gemini key, the order agent uses a deterministic fallback parser. It still creates the same reviewable proposal and never confirms the order.
            </p>
          </div>
        </aside>
      </div>
    </>
  );
}
