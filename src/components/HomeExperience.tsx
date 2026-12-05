'use client';

import React, { useState } from 'react';
import { AnimatePresence } from 'framer-motion';
import Navbar from './Navbar';
import Hero from './Hero';
import BehindDessertGroove from './BehindDessertGroove';
import CustomCakes from './CustomCakes';
import QuickMenu from './QuickMenu';
import Gallery from './Gallery';
import InstagramSection from './InstagramSection';
import Testimonials from './Testimonials';
import FAQ from './FAQ';
import Footer from './Footer';
import ProductModal from './ProductModal';
import CartDrawer from './CartDrawer';
import CinematicLoader from './CinematicLoader';
import type { Catalogue } from '../lib/types';

export default function HomeExperience({ catalogue }: { catalogue: Catalogue }) {
  const [isLoaded, setIsLoaded] = useState(false);

  return (
    <>
      <AnimatePresence mode="wait">
        {!isLoaded && <CinematicLoader onComplete={() => setIsLoaded(true)} />}
      </AnimatePresence>

      <div className={isLoaded ? 'entrance-ready' : 'layout-locked'}>
        <Navbar startAnimation={isLoaded} />
        <main>
          <Hero startAnimation={isLoaded} />
          <BehindDessertGroove />
          <QuickMenu catalogue={catalogue} />
          <CustomCakes />
          <Gallery />
          <InstagramSection />
          <Testimonials />
          <FAQ />
        </main>
        <Footer />
        <ProductModal />
        <CartDrawer />
      </div>
    </>
  );
}
