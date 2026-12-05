import HomeExperience from '../components/HomeExperience';
import { getPublicCatalogue } from '../lib/api';

export default async function Home() {
  const catalogue = await getPublicCatalogue();
  return <HomeExperience catalogue={catalogue} />;
}
