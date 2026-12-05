'use client';

import React, { createContext, useContext, useState, useEffect } from 'react';
import { MenuItem } from '../data/menu';
import { apiPath } from '../lib/api';

export interface CartItem {
  product: MenuItem;
  quantity: number;
}

interface CartContextType {
  cart: CartItem[];
  cartCount: number;
  cartTotal: number;
  addToCart: (product: MenuItem, quantity: number) => void;
  updateQuantity: (productId: string, quantity: number) => void;
  removeFromCart: (productId: string) => void;
  clearCart: () => void;
  isCartOpen: boolean;
  setCartOpen: (open: boolean) => void;
  activeDetailsProduct: MenuItem | null;
  setActiveDetailsProduct: (product: MenuItem | null) => void;
  triggerWhatsAppOrder: () => void;
  activeMenuCategory: string;
  setActiveMenuCategory: (category: string) => void;
  toastMessage: string | null;
}

const CartContext = createContext<CartContextType | undefined>(undefined);

export const CartProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [cart, setCart] = useState<CartItem[]>([]);
  const [isCartOpen, setCartOpen] = useState(false);
  const [activeDetailsProduct, setActiveDetailsProduct] = useState<MenuItem | null>(null);
  const [activeMenuCategory, setActiveMenuCategory] = useState<string>('cakes');
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  // Load cart from localStorage on mount
  useEffect(() => {
    const savedCart = localStorage.getItem('dessert_groove_cart');
    if (savedCart) {
      try {
        const parsed = JSON.parse(savedCart);
        setTimeout(() => {
          setCart(parsed);
        }, 0);
      } catch (e) {
        console.error('Failed to parse cart from localStorage', e);
      }
    }
  }, []);

  // Save cart to localStorage on changes
  useEffect(() => {
    localStorage.setItem('dessert_groove_cart', JSON.stringify(cart));
  }, [cart]);

  // Refresh saved carts against the live catalogue so a stale localStorage price
  // never becomes the price shown to a customer after the owner edits the menu.
  useEffect(() => {
    if (window.location.pathname.startsWith('/admin')) return;
    let active = true;
    fetch(apiPath('/api/v1/public/catalogue'))
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!active || !data?.products) return;
        const currentProducts = new Map<string, MenuItem>(
          data.products.map((product: MenuItem) => [product.id, product])
        );
        setCart((previous) =>
          previous.map((item) => {
            const current = currentProducts.get(item.product.id);
            return current
              ? { ...item, product: { ...item.product, ...current } }
              : { ...item, product: { ...item.product, image: '/images/placeholder.svg' } };
          })
        );
      })
      .catch(() => {
        // Keep the last known cart usable while the API is offline.
      });
    return () => {
      active = false;
    };
  }, []);

  const addToCart = (product: MenuItem, quantity: number) => {
    if (quantity <= 0) return;
    setCart((prevCart) => {
      const existingItem = prevCart.find((item) => item.product.id === product.id);
      if (existingItem) {
        return prevCart.map((item) =>
          item.product.id === product.id
            ? { ...item, quantity: item.quantity + quantity }
            : item
        );
      }
      return [...prevCart, { product, quantity }];
    });

    setToastMessage(`"${product.name}" added to cart`);
    setTimeout(() => {
      setToastMessage(null);
    }, 2500);
  };

  const updateQuantity = (productId: string, quantity: number) => {
    if (quantity <= 0) {
      removeFromCart(productId);
      return;
    }
    setCart((prevCart) =>
      prevCart.map((item) =>
        item.product.id === productId ? { ...item, quantity } : item
      )
    );
  };

  const removeFromCart = (productId: string) => {
    setCart((prevCart) => prevCart.filter((item) => item.product.id !== productId));
  };

  const clearCart = () => {
    setCart([]);
  };

  const cartCount = cart.reduce((count, item) => count + item.quantity, 0);
  const cartTotal = cart.reduce((total, item) => total + item.product.price * item.quantity, 0);

  const triggerWhatsAppOrder = () => {
    if (cart.length === 0) return;

    const phoneNumber = '9158555032';
    
    let itemsText = '';
    cart.forEach((item) => {
      itemsText += `\n• *${item.product.name}* x ${item.quantity} — ₹${item.product.price * item.quantity}`;
      if (item.product.description) {
        itemsText += `\n  _${item.product.description}_`;
      }
    });

    const message = `Hi Subha,

I would like to place an order.

*Items Ordered:* ${itemsText}
*Total Amount:* ₹${cartTotal}

Please let me know the next steps.

Thank you.`;

    const encodedMessage = encodeURIComponent(message);
    const whatsappUrl = `https://wa.me/${phoneNumber}?text=${encodedMessage}`;
    window.open(whatsappUrl, '_blank');
    clearCart();
  };

  return (
    <CartContext.Provider
      value={{
        cart,
        cartCount,
        cartTotal,
        addToCart,
        updateQuantity,
        removeFromCart,
        clearCart,
        isCartOpen,
        setCartOpen,
        activeDetailsProduct,
        setActiveDetailsProduct,
        triggerWhatsAppOrder,
        activeMenuCategory,
        setActiveMenuCategory,
        toastMessage,
      }}
    >
      {children}
    </CartContext.Provider>
  );
};

export const useCart = () => {
  const context = useContext(CartContext);
  if (context === undefined) {
    throw new Error('useCart must be used within a CartProvider');
  }
  return context;
};
