'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { ImagePlus, Plus, RefreshCw, Save, Search, Trash2 } from 'lucide-react';
import {
  adminApi,
  type AdminProduct,
} from '../../../lib/admin-api';
import type { CatalogueCategory } from '../../../lib/types';

type EditableProduct = AdminProduct & { _dirty?: boolean };

const emptyForm = {
  name: '',
  category: 'cakes',
  price: '',
  unit: 'Pc',
  description: '',
  subcategory: '',
};

export default function AdminProductsPage() {
  const [products, setProducts] = useState<EditableProduct[]>([]);
  const [categories, setCategories] = useState<CatalogueCategory[]>([]);
  const [q, setQ] = useState('');
  const [category, setCategory] = useState('');
  const [includeArchived, setIncludeArchived] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [creating, setCreating] = useState(false);
  const qRef = useRef(q);

  useEffect(() => {
    qRef.current = q;
  }, [q]);

  const load = () => {
    setLoading(true);
    setError('');
    const params = new URLSearchParams();
    if (q.trim()) params.set('q', q.trim());
    if (category) params.set('category', category);
    if (includeArchived) params.set('include_archived', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';
    Promise.all([adminApi.products(query), adminApi.categories()])
      .then(([nextProducts, nextCategories]) => {
        setProducts(nextProducts);
        setCategories(nextCategories);
      })
      .catch((nextError) => setError(nextError instanceof Error ? nextError.message : 'Could not load products'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams();
    if (qRef.current.trim()) params.set('q', qRef.current.trim());
    if (category) params.set('category', category);
    if (includeArchived) params.set('include_archived', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';
    void (async () => {
      try {
        const [nextProducts, nextCategories] = await Promise.all([
          adminApi.products(query),
          adminApi.categories(),
        ]);
        if (!active) return;
        setProducts(nextProducts);
        setCategories(nextCategories);
      } catch (nextError) {
        if (active) setError(nextError instanceof Error ? nextError.message : 'Could not load products');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [category, includeArchived]);

  const visibleProducts = useMemo(() => products, [products]);

  const updateProduct = (slug: string, patch: Partial<EditableProduct>) => {
    setProducts((current) =>
      current.map((product) =>
        product.slug === slug ? { ...product, ...patch, _dirty: true } : product
      )
    );
  };

  const saveProduct = async (product: EditableProduct) => {
    setError('');
    setNotice('');
    try {
      const updated = await adminApi.updateProduct(product.slug, {
        name: product.name,
        category: product.category,
        price: Number(product.price),
        unit: product.unit,
        description: product.description,
        subcategory: product.subcategory || null,
        isAvailable: product.isAvailable,
        isFeatured: product.isFeatured,
        sortOrder: Number(product.sortOrder),
      });
      setProducts((current) =>
        current.map((row) => (row.slug === product.slug ? { ...updated, _dirty: false } : row))
      );
      setNotice(`Saved ${updated.name}`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not save product');
    }
  };

  const archiveProduct = async (product: EditableProduct) => {
    if (!window.confirm(`Archive ${product.name}? Existing orders keep their price snapshot.`)) return;
    setError('');
    try {
      const updated = await adminApi.archiveProduct(product.slug);
      setProducts((current) =>
        current.map((row) => (row.slug === product.slug ? { ...updated, _dirty: false } : row))
      );
      setNotice(`${product.name} archived`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not archive product');
    }
  };

  const uploadImage = async (product: EditableProduct, file: File | undefined) => {
    if (!file) return;
    setError('');
    try {
      const updated = await adminApi.uploadImage(product.slug, file);
      setProducts((current) =>
        current.map((row) => (row.slug === product.slug ? { ...updated, _dirty: false } : row))
      );
      setNotice(`Image updated for ${product.name}`);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not upload image');
    }
  };

  const createProduct = async (event: React.FormEvent) => {
    event.preventDefault();
    setCreating(true);
    setError('');
    try {
      await adminApi.createProduct({
        name: form.name,
        category: form.category,
        price: Number(form.price),
        unit: form.unit,
        description: form.description,
        subcategory: form.subcategory || null,
        isAvailable: true,
      });
      setForm(emptyForm);
      setShowCreate(false);
      setNotice(`${form.name} created`);
      load();
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not create product');
    } finally {
      setCreating(false);
    }
  };

  return (
    <>
      <header className="admin-page-header">
        <div>
          <span className="admin-eyebrow">Catalogue</span>
          <h1>Products</h1>
          <p>Edit prices, availability, descriptions, and images. The database is the source of truth for the storefront.</p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="admin-btn secondary" onClick={load} disabled={loading} type="button">
            <RefreshCw size={15} /> Refresh
          </button>
          <button className="admin-btn gold" onClick={() => setShowCreate((value) => !value)} type="button">
            <Plus size={15} /> New product
          </button>
        </div>
      </header>

      {error && <div className="admin-error" style={{ marginBottom: 12 }}>{error}</div>}
      {notice && <div className="admin-success" style={{ marginBottom: 12 }}>{notice}</div>}

      {showCreate && (
        <section className="admin-card" style={{ marginBottom: 18 }}>
          <div className="admin-card-header"><h2>New product</h2></div>
          <form className="admin-card-body admin-form-grid" onSubmit={createProduct}>
            <label className="admin-field">
              Name
              <input className="admin-input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} required />
            </label>
            <label className="admin-field">
              Category
              <select className="admin-select" value={form.category} onChange={(event) => setForm({ ...form, category: event.target.value })}>
                {categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
            <label className="admin-field">
              Price (₹)
              <input className="admin-input" type="number" min="0" value={form.price} onChange={(event) => setForm({ ...form, price: event.target.value })} required />
            </label>
            <label className="admin-field">
              Unit
              <input className="admin-input" value={form.unit} onChange={(event) => setForm({ ...form, unit: event.target.value })} required />
            </label>
            <label className="admin-field">
              Subcategory
              <input className="admin-input" value={form.subcategory} onChange={(event) => setForm({ ...form, subcategory: event.target.value })} placeholder="Optional" />
            </label>
            <label className="admin-field" style={{ gridColumn: '1 / -1' }}>
              Description
              <textarea className="admin-textarea" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} />
            </label>
            <div>
              <button className="admin-btn gold" type="submit" disabled={creating}>{creating ? 'Creating…' : 'Create product'}</button>
            </div>
          </form>
        </section>
      )}

      <div className="admin-toolbar">
        <div style={{ position: 'relative' }}>
          <Search size={15} style={{ position: 'absolute', left: 10, top: 11, color: 'var(--color-text-muted)' }} />
          <input
            className="admin-input"
            style={{ paddingLeft: 32, minWidth: 220 }}
            placeholder="Search products"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') load(); }}
          />
        </div>
        <select className="admin-select" value={category} onChange={(event) => setCategory(event.target.value)}>
          <option value="">All categories</option>
          {categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
        <label className="admin-checkbox">
          <input type="checkbox" checked={includeArchived} onChange={(event) => setIncludeArchived(event.target.checked)} />
          Include archived
        </label>
        <button className="admin-btn secondary" type="button" onClick={load}>Filter</button>
        <span className="admin-muted">{visibleProducts.length} product(s)</span>
      </div>

      {loading ? (
        <div className="admin-card admin-empty">Loading catalogue…</div>
      ) : visibleProducts.length === 0 ? (
        <div className="admin-card admin-empty">No products match these filters.</div>
      ) : (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Image</th>
                <th>Name</th>
                <th>Category</th>
                <th>Price</th>
                <th>Unit</th>
                <th>Subcategory</th>
                <th>Available</th>
                <th>Featured</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {visibleProducts.map((product) => (
                <tr key={product.slug} className={product._dirty ? 'dirty' : ''}>
                  <td>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      className="admin-thumb"
                      src={product.image}
                      alt={product.name}
                      onError={(event) => { event.currentTarget.src = '/images/placeholder.svg'; }}
                    />
                  </td>
                  <td>
                    <input className="admin-input" value={product.name} onChange={(event) => updateProduct(product.slug, { name: event.target.value })} />
                    <div className="admin-muted" style={{ marginTop: 4 }}>{product.slug}</div>
                  </td>
                  <td>
                    <select className="admin-select" value={product.category} onChange={(event) => updateProduct(product.slug, { category: event.target.value })}>
                      {categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                    </select>
                  </td>
                  <td>
                    <input className="admin-input" type="number" min="0" value={product.price} onChange={(event) => updateProduct(product.slug, { price: Number(event.target.value) })} />
                  </td>
                  <td>
                    <input className="admin-input" style={{ width: 100 }} value={product.unit} onChange={(event) => updateProduct(product.slug, { unit: event.target.value })} />
                  </td>
                  <td>
                    <input className="admin-input" value={product.subcategory || ''} onChange={(event) => updateProduct(product.slug, { subcategory: event.target.value })} placeholder="—" />
                  </td>
                  <td>
                    <input type="checkbox" checked={product.isAvailable} onChange={(event) => updateProduct(product.slug, { isAvailable: event.target.checked })} aria-label="Available" />
                  </td>
                  <td>
                    <input type="checkbox" checked={product.isFeatured} onChange={(event) => updateProduct(product.slug, { isFeatured: event.target.checked })} aria-label="Featured" />
                  </td>
                  <td>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <button className="admin-btn gold" type="button" disabled={!product._dirty} onClick={() => saveProduct(product)}>
                        <Save size={13} /> Save
                      </button>
                      <label className="admin-btn secondary" style={{ cursor: 'pointer' }}>
                        <ImagePlus size={13} /> Image
                        <input type="file" accept="image/*" hidden onChange={(event) => uploadImage(product, event.target.files?.[0])} />
                      </label>
                      <button className="admin-btn danger" type="button" onClick={() => archiveProduct(product)}>
                        <Trash2 size={13} /> Archive
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="admin-muted" style={{ marginTop: 12 }}>
        Missing images show a neutral bakery placeholder. Upload the real photo here; the public page picks it up on the next load.
      </p>
    </>
  );
}
