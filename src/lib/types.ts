import { MenuItem } from '../data/menu';

export interface CatalogueCategory {
  id: string;
  slug?: string;
  name: string;
  icon: string;
  note?: string | null;
  sortOrder?: number;
}

export interface Catalogue {
  categories: CatalogueCategory[];
  products: MenuItem[];
  generatedAt?: string;
}
