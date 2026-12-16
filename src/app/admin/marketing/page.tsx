'use client';

import { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Clipboard,
  Copy,
  Loader2,
  Megaphone,
  Package,
  RefreshCw,
  Save,
  Sparkles,
} from 'lucide-react';
import {
  adminApi,
  type AdminProduct,
  type MarketingDraft,
  type MarketingPreview,
} from '../../../lib/admin-api';
import { inr, shortDate } from '../../../lib/format';

const PLATFORMS = [
  { value: 'instagram', label: 'Instagram' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'facebook', label: 'Facebook' },
];

const TONES = [
  { value: 'warm', label: 'Warm' },
  { value: 'playful', label: 'Playful' },
  { value: 'professional', label: 'Professional' },
];

export default function MarketingPage() {
  const [products, setProducts] = useState<AdminProduct[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [platform, setPlatform] = useState('instagram');
  const [tone, setTone] = useState('warm');
  const [preview, setPreview] = useState<MarketingPreview | null>(null);
  const [drafts, setDrafts] = useState<MarketingDraft[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [nextProducts, nextDrafts] = await Promise.all([
        adminApi.products('?include_archived=false'),
        adminApi.marketingDrafts(),
      ]);
      setProducts(nextProducts.filter((product) => product.isAvailable));
      setDrafts(nextDrafts);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not load marketing data');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([adminApi.products('?include_archived=false'), adminApi.marketingDrafts()])
      .then(([nextProducts, nextDrafts]) => {
        if (!active) return;
        setProducts(nextProducts.filter((product) => product.isAvailable));
        setDrafts(nextDrafts);
      })
      .catch((nextError) => {
        if (active) {
          setError(nextError instanceof Error ? nextError.message : 'Could not load marketing data');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const toggleProduct = (slug: string) => {
    setSelected((current) =>
      current.includes(slug) ? current.filter((value) => value !== slug) : [...current, slug],
    );
  };

  const generate = async () => {
    setGenerating(true);
    setError('');
    setNotice('');
    setCopied(false);
    try {
      setPreview(
        await adminApi.generateMarketing({
          productIds: selected,
          platform,
          tone,
        }),
      );
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not generate a preview');
    } finally {
      setGenerating(false);
    }
  };

  const copyPreview = async () => {
    if (!preview) return;
    const text = [preview.title, preview.body, preview.hashtags].filter(Boolean).join('\n\n');
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError('Could not copy to the clipboard. Select the text manually instead.');
    }
  };

  const saveDraft = async () => {
    if (!preview) return;
    setSaving(true);
    setError('');
    try {
      const draft = await adminApi.saveMarketingDraft({
        platform: preview.platform,
        title: preview.title,
        body: preview.body,
        hashtags: preview.hashtags,
        product_ids: selected,
      });
      setDrafts((current) => [draft, ...current]);
      setNotice(`Saved draft #${draft.id}.`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not save the draft');
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Grounded in the live catalogue</span>
          <h1>Marketing</h1>
          <p>
            Pick real products and generate a promo draft from their live names, prices, and
            descriptions. Nothing about discounts, ingredients, or availability is invented.
          </p>
        </div>
        <button className="admin-btn secondary" type="button" onClick={load} disabled={loading}>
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

      <div className="marketing-grid">
        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>
                <Package size={16} /> Choose products
              </h2>
              <p className="admin-card-subtitle">
                Only available products can be promoted. Select none to use featured products.
              </p>
            </div>
            <span className="admin-pill">{selected.length || 'auto'} selected</span>
          </div>
          <div className="admin-card-body marketing-controls">
            <div className="marketing-product-list">
              {loading ? (
                <div className="admin-empty">Loading catalogue…</div>
              ) : products.length === 0 ? (
                <div className="admin-empty-state compact">
                  <Package size={24} />
                  <strong>No available products</strong>
                  <span>Mark products as available in the catalogue first.</span>
                </div>
              ) : (
                products.map((product) => {
                  const active = selected.includes(product.slug);
                  return (
                    <button
                      type="button"
                      key={product.slug}
                      className={`marketing-product ${active ? 'active' : ''}`}
                      onClick={() => toggleProduct(product.slug)}
                      aria-pressed={active}
                    >
                      <span className="marketing-product-check">{active && <Check size={13} />}</span>
                      <span className="marketing-product-body">
                        <strong>{product.name}</strong>
                        <small>
                          {inr(product.price)} / {product.unit} · {product.categoryName}
                        </small>
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            <div className="marketing-options">
              <label className="admin-field">
                Platform
                <select
                  className="admin-select"
                  value={platform}
                  onChange={(event) => setPlatform(event.target.value)}
                >
                  {PLATFORMS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="admin-field">
                Tone
                <select
                  className="admin-select"
                  value={tone}
                  onChange={(event) => setTone(event.target.value)}
                >
                  {TONES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <button className="admin-btn gold" type="button" onClick={generate} disabled={generating}>
                {generating ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}
                {generating ? 'Generating…' : 'Generate preview'}
              </button>
            </div>

          </div>
        </section>

        <section className="admin-card">
          <div className="admin-card-header">
            <div>
              <h2>
                <Megaphone size={16} /> Preview
              </h2>
              <p className="admin-card-subtitle">
                Review before copying or saving. Nothing is published automatically.
              </p>
            </div>
            {preview && (
              <span className="admin-pill amber">
                {preview.platform} · {preview.tone}
              </span>
            )}
          </div>
          <div className="admin-card-body">
            {!preview ? (
              <div className="admin-empty-state">
                <Megaphone size={26} />
                <strong>No preview yet</strong>
                <span>
                  Select one or more products, choose a platform and tone, then generate a draft.
                </span>
              </div>
            ) : (
              <div className="marketing-preview">
                <div className="marketing-preview-meta">
                  <span className="admin-pill green">
                    <Check size={12} /> grounded in catalogue
                  </span>
                  <span className="admin-muted">
                    {preview.productNames.length
                      ? preview.productNames.join(', ')
                      : 'No catalogue products'}
                  </span>
                </div>
                <h3>{preview.title}</h3>
                <p className="marketing-preview-body">{preview.body}</p>
                {preview.hashtags && <p className="marketing-hashtags">{preview.hashtags}</p>}
                <div className="marketing-preview-actions">
                  <button className="admin-btn secondary" type="button" onClick={copyPreview}>
                    {copied ? <Check size={15} /> : <Copy size={15} />}
                    {copied ? 'Copied' : 'Copy text'}
                  </button>
                  <button className="admin-btn gold" type="button" onClick={saveDraft} disabled={saving}>
                    {saving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
                    {saving ? 'Saving…' : 'Save draft'}
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>

        <section className="admin-card marketing-drafts-card">
          <div className="admin-card-header">
            <div>
              <h2>
                <Clipboard size={16} /> Saved drafts
              </h2>
              <p className="admin-card-subtitle">Recent promotional drafts.</p>
            </div>
          </div>
          {drafts.length === 0 ? (
            <div className="admin-empty">No drafts saved yet.</div>
          ) : (
            <ul className="marketing-draft-list">
              {drafts.slice(0, 8).map((draft) => (
                <li key={draft.id}>
                  <div>
                    <strong>{draft.title}</strong>
                    <span>
                      {draft.platform} · {shortDate(draft.createdAt)}
                    </span>
                  </div>
                  <span className="admin-pill">{draft.status}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}
