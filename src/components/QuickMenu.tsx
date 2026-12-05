'use client';

import React from 'react';
import { MENU_DATA, CATEGORIES, MenuItem } from '../data/menu';
import { useCart } from '../context/CartContext';
import { motion } from 'framer-motion';
import { Leaf, Recycle } from 'lucide-react';
import type { Catalogue, CatalogueCategory } from '../lib/types';

const CHOCOLATE_CAKE_IDS = [
  'cake-black-forest',
  'cake-chocolate-ganache',
  'cake-chocolate-mousse',
  'cake-cookie-cream',
  'cake-chocolate-orange',
  'cake-chocolate-tit-bits',
  'cake-irish-cream',
];

interface QuickMenuProps {
  catalogue?: Catalogue;
}

export const QuickMenu: React.FC<QuickMenuProps> = ({ catalogue }) => {
  const { setActiveMenuCategory, setActiveDetailsProduct } = useCart();

  const categories: CatalogueCategory[] = catalogue
    ? catalogue.categories
    : CATEGORIES.map((category) => ({
        id: category.id,
        name: category.name,
        icon: category.icon,
        note: 'note' in category ? category.note : null,
      }));
  const products = catalogue ? catalogue.products : MENU_DATA;

  const handleItemClick = (item: MenuItem) => {
    setActiveMenuCategory(item.category);
    setActiveDetailsProduct(item);
  };

  const renderItem = (item: MenuItem) => (
    <li
      key={item.id}
      className="quick-item-row clickable-quick-item"
      onClick={() => handleItemClick(item)}
    >
      <span className="quick-item-name">{item.name}</span>
      <span className="quick-item-dots" />
      <span className="quick-item-price-block">
        <span className="quick-price">₹{item.price}</span>
        <span className="quick-unit">/{item.unit}</span>
      </span>
    </li>
  );

  const renderCakeGroups = (categoryItems: MenuItem[]) => {
    if (categoryItems.some((item) => item.subcategory)) {
      const groupNames = Array.from(
        new Set(categoryItems.map((item) => item.subcategory || 'Other Cakes'))
      );
      return groupNames.map((groupName) => {
        const items = categoryItems.filter(
          (item) => (item.subcategory || 'Other Cakes') === groupName
        );
        if (!items.length) return null;
        return (
          <div key={groupName} className="quick-menu-category-card">
            <h3 className="quick-category-title">
              <span className="category-icon">{groupName.includes('Chocolate') ? '🍫' : '🍰'}</span>{' '}
              {groupName}
            </h3>
            <div className="quick-category-divider" />
            <ul className="quick-items-list">{items.map(renderItem)}</ul>
          </div>
        );
      });
    }

    const chocolateCakes = categoryItems.filter((item) => CHOCOLATE_CAKE_IDS.includes(item.id));
    const classicCakes = categoryItems.filter((item) => !CHOCOLATE_CAKE_IDS.includes(item.id));

    return (
      <>
        {chocolateCakes.length > 0 && (
          <div className="quick-menu-category-card">
            <h3 className="quick-category-title">
              <span className="category-icon">🍫</span> Chocolate Cakes
            </h3>
            <div className="quick-category-divider" />
            <ul className="quick-items-list">{chocolateCakes.map(renderItem)}</ul>
          </div>
        )}
        {classicCakes.length > 0 && (
          <div className="quick-menu-category-card">
            <h3 className="quick-category-title">
              <span className="category-icon">🍰</span> Classic &amp; Fruit Cakes
            </h3>
            <div className="quick-category-divider" />
            <ul className="quick-items-list">{classicCakes.map(renderItem)}</ul>
          </div>
        )}
      </>
    );
  };

  return (
    <section id="quick-menu" className="quick-menu-section">
      <div className="container">
        <div className="section-header text-center">
          <span className="section-badge">Fast &amp; Simple</span>
          <h2 className="section-title">Quick Price List</h2>
          <div className="section-divider" />
          <p className="section-description">
            New here? Here&apos;s how to order:<br />
            <strong>
              Choose your items &rarr; Add to cart &rarr; Review your order &rarr; Confirm your order
            </strong>
          </p>
        </div>

        <div className="quick-menu-grid">
          {categories.map((category) => {
            const categoryItems = products.filter((item) => item.category === category.id);
            if (categoryItems.length === 0) return null;

            if (category.id === 'cakes') {
              return <React.Fragment key={category.id}>{renderCakeGroups(categoryItems)}</React.Fragment>;
            }

            return (
              <div key={category.id} className="quick-menu-category-card">
                <h3 className="quick-category-title">
                  <span className="category-icon">{category.icon}</span> {category.name}
                </h3>
                {category.note && (
                  <p
                    className="quick-category-note"
                    style={{
                      fontSize: '0.8rem',
                      color: 'var(--color-gold)',
                      margin: '4px 0 8px 0',
                      fontStyle: 'italic',
                    }}
                  >
                    {category.note}
                  </p>
                )}
                <div className="quick-category-divider" />
                <ul className="quick-items-list">{categoryItems.map(renderItem)}</ul>
              </div>
            );
          })}
        </div>

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.5 }}
          className="eco-khadi-banner-warm mt-12"
        >
          <div className="eco-khadi-content-warm">
            <div className="eco-badge-warm inline-flex items-center gap-1.5">
              <Leaf size={14} className="gold-text" />
              <span>100% Compostable Handmade Khadi Box</span>
            </div>
            <h3 className="eco-khadi-heading-warm">Eco-Friendly Packaging &amp; Refill Rewards</h3>
            <p className="eco-khadi-text-warm">
              Prices mentioned are inclusive of the box. Our boxes are crafted from{' '}
              <strong>handmade Khadi paper</strong> and pasted with{' '}
              <strong>tamarind seed gel</strong>. It is 100% compostable. Save your box and refill on
              your next purchase!
            </p>
            <div className="eco-khadi-tagline-warm flex-center gap-2">
              <Recycle size={16} />
              <span>SAVE PAPER! SAVE MONEY! ENJOY THE GOODNESS</span>
            </div>
          </div>
        </motion.div>
      </div>
    </section>
  );
};

export default QuickMenu;
