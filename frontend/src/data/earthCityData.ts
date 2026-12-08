export interface CityBuildingPin {
  id: string;
  businessName: string;
  address: string;
  category: string;
  rating: string;
  leadTag: string;
  /** Grid position in city world units */
  x: number;
  z: number;
  /** Footprint width, depth, and height */
  w: number;
  d: number;
  h: number;
  /** Architectural style index (0 = glass tower, 1 = commercial modern, 2 = warm concrete/brick) */
  style: 0 | 1 | 2;
  /** Whether to show a prominent floating business card with leader stem (prevents clutter on distant roofs) */
  featuredCard: boolean;
  /** Centerpiece hero tower */
  isHero?: boolean;
}

export interface TargetCityConfig {
  id: string;
  name: string;
  country: string;
  lat: number;
  lon: number;
  headlineMetric: string;
  buildings: CityBuildingPin[];
}

/**
 * Customize target city coordinates and building business pins below.
 * Every entry in `buildings` receives a 3D rooftop Google Maps pin; entries with
 * `featuredCard: true` also render a depth-scaled floating info card anchored above the pin.
 */
const BASE_CITY_LAYOUT: Array<Omit<CityBuildingPin, 'businessName' | 'address' | 'category' | 'rating' | 'leadTag'>> = [
  // Centerpiece Hero Glass Tower
  { id: 'b-hero', x: 0, z: 0, w: 2.3, d: 2.3, h: 5.8, style: 0, featuredCard: true, isHero: true },

  // Inner Ring (Prominent foreground & midground commercial buildings)
  { id: 'b-1', x: -3.4, z: 1.8, w: 1.8, d: 1.7, h: 3.4, style: 1, featuredCard: true },
  { id: 'b-2', x: 3.3, z: 2.1, w: 1.9, d: 1.6, h: 3.1, style: 2, featuredCard: true },
  { id: 'b-3', x: -3.2, z: -2.6, w: 1.8, d: 1.9, h: 4.1, style: 0, featuredCard: true },
  { id: 'b-4', x: 3.5, z: -2.4, w: 1.7, d: 1.8, h: 3.7, style: 1, featuredCard: true },
  { id: 'b-5', x: 0.2, z: 3.6, w: 2.1, d: 1.5, h: 2.5, style: 2, featuredCard: true },
  { id: 'b-6', x: -0.3, z: -3.7, w: 2.0, d: 1.7, h: 3.9, style: 0, featuredCard: false },

  // Mid Ring
  { id: 'b-7', x: -6.2, z: 0.4, w: 1.7, d: 1.8, h: 3.2, style: 2, featuredCard: true },
  { id: 'b-8', x: 6.3, z: 0.2, w: 1.8, d: 1.9, h: 3.5, style: 0, featuredCard: true },
  { id: 'b-9', x: -5.8, z: 3.6, w: 1.7, d: 1.6, h: 2.6, style: 1, featuredCard: false },
  { id: 'b-10', x: 5.9, z: 3.5, w: 1.8, d: 1.6, h: 2.7, style: 2, featuredCard: false },
  { id: 'b-11', x: -5.9, z: -3.2, w: 1.9, d: 1.7, h: 3.6, style: 1, featuredCard: false },
  { id: 'b-12', x: 6.0, z: -3.3, w: 1.8, d: 1.8, h: 3.3, style: 0, featuredCard: false },
  { id: 'b-13', x: -2.8, z: 5.5, w: 1.7, d: 1.5, h: 2.2, style: 2, featuredCard: false },
  { id: 'b-14', x: 2.9, z: 5.4, w: 1.8, d: 1.5, h: 2.4, style: 1, featuredCard: false },

  // Outer Urban Skyline Ring (All receive 3D rooftop Google Maps pins for dense real-city look)
  { id: 'b-15', x: -3.4, z: -6.2, w: 1.9, d: 1.7, h: 4.3, style: 0, featuredCard: false },
  { id: 'b-16', x: 0.4, z: -6.5, w: 2.0, d: 1.8, h: 4.6, style: 1, featuredCard: false },
  { id: 'b-17', x: 3.8, z: -6.1, w: 1.8, d: 1.7, h: 3.8, style: 2, featuredCard: false },
  { id: 'b-18', x: -8.6, z: -1.4, w: 1.7, d: 1.8, h: 3.0, style: 1, featuredCard: false },
  { id: 'b-19', x: 8.8, z: -1.6, w: 1.8, d: 1.7, h: 3.4, style: 0, featuredCard: false },
  { id: 'b-20', x: -8.5, z: 2.4, w: 1.6, d: 1.7, h: 2.4, style: 2, featuredCard: false },
  { id: 'b-21', x: 8.6, z: 2.2, w: 1.7, d: 1.6, h: 2.6, style: 1, featuredCard: false },
  { id: 'b-22', x: -6.6, z: -6.3, w: 1.8, d: 1.7, h: 3.5, style: 2, featuredCard: false },
  { id: 'b-23', x: 6.7, z: -6.2, w: 1.8, d: 1.8, h: 3.9, style: 1, featuredCard: false },
  { id: 'b-24', x: -0.2, z: 6.4, w: 1.9, d: 1.4, h: 2.0, style: 1, featuredCard: false },
  { id: 'b-25', x: -8.8, z: -4.8, w: 1.7, d: 1.6, h: 3.2, style: 0, featuredCard: false },
  { id: 'b-26', x: 8.9, z: -4.9, w: 1.7, d: 1.7, h: 3.1, style: 2, featuredCard: false },
];

function hydrateBuildings(
  entries: Array<{ businessName: string; address: string; category: string; rating: string; leadTag: string }>
): CityBuildingPin[] {
  return BASE_CITY_LAYOUT.map((slot, i) => {
    const meta = entries[i % entries.length];
    return {
      ...slot,
      ...meta,
    };
  });
}

export const TARGET_CITIES: TargetCityConfig[] = [
  {
    id: 'dhaka',
    name: 'Gulshan, Dhaka',
    country: 'Bangladesh',
    lat: 23.79,
    lon: 90.41,
    headlineMetric: '1,180 Leads · 342 No Website',
    buildings: hydrateBuildings([
      { businessName: 'Tech Solutions BD', address: 'Gulshan Ave, Dhaka', category: 'Tech Office', rating: '4.9', leadTag: 'Verified Email' },
      { businessName: 'City Dental Care', address: 'Road 45, Gulshan 2', category: 'Clinic', rating: '4.8', leadTag: 'No Website' },
      { businessName: 'Urban Roast Cafe', address: 'Banani 11, Dhaka', category: 'Cafe', rating: '4.7', leadTag: 'SEO 58/100' },
      { businessName: 'Prime HVAC & Cooling', address: 'Tejgaon Link Rd', category: 'HVAC', rating: '4.9', leadTag: 'No Website' },
      { businessName: 'Skyline Hotel & Suites', address: 'Kemal Ataturk Ave', category: 'Hotel', rating: '4.6', leadTag: 'Verified Email' },
      { businessName: 'Metro Retail Plaza', address: 'Gulshan Circle 1', category: 'Retail', rating: '4.7', leadTag: 'No Website' },
      { businessName: 'Apex Legal Advisory', address: 'Mohakhali C/A', category: 'Law Firm', rating: '4.8', leadTag: 'Verified Email' },
      { businessName: 'Nova Diagnostic Lab', address: 'Baridhara Park Rd', category: 'Clinic', rating: '4.9', leadTag: 'SEO 64/100' },
      { businessName: 'Crest Builders Ltd', address: 'Gulshan South Ave', category: 'Contractor', rating: '4.6', leadTag: 'No Website' },
    ]),
  },
  {
    id: 'london',
    name: 'East London',
    country: 'United Kingdom',
    lat: 51.51,
    lon: -0.05,
    headlineMetric: '1,248 Leads · 386 No Website',
    buildings: hydrateBuildings([
      { businessName: 'Apex Plumbing & Heating', address: '214 Mile End Rd, E1', category: 'Plumber', rating: '4.9', leadTag: 'No Website' },
      { businessName: 'Pearl Dental Studio', address: '18 Cabot Sq, Canary Wharf', category: 'Dentist', rating: '4.8', leadTag: 'Verified Email' },
      { businessName: 'Summit Roofing Co.', address: '92 Mare St, Hackney', category: 'Roofer', rating: '4.8', leadTag: 'No Website' },
      { businessName: 'BrightSpark Electrical', address: '44 High St, Stratford', category: 'Electrician', rating: '4.7', leadTag: 'Verified Email' },
      { businessName: 'CityFlow HVAC Engineers', address: '110 Bow Rd, E3', category: 'HVAC', rating: '4.8', leadTag: 'SEO 72/100' },
      { businessName: 'Thames Brew Coffee', address: '65 Commercial St, E1', category: 'Cafe', rating: '4.9', leadTag: 'Verified Email' },
      { businessName: 'Docklands Boutique Hotel', address: '9 Marsh Wall, E14', category: 'Hotel', rating: '4.6', leadTag: 'SEO 61/100' },
      { businessName: 'FreshNest Cleaners', address: '31 Roman Rd, Bow', category: 'Cleaning', rating: '4.7', leadTag: 'No Website' },
      { businessName: 'EastEnd Auto Clinic', address: '128 Whitechapel Rd', category: 'Auto Repair', rating: '4.8', leadTag: 'No Website' },
    ]),
  },
  {
    id: 'newyork',
    name: 'Midtown, New York',
    country: 'United States',
    lat: 40.75,
    lon: -73.98,
    headlineMetric: '1,540 Leads · 428 No Website',
    buildings: hydrateBuildings([
      { businessName: 'Empire Cloud Studios', address: '350 5th Ave, Midtown', category: 'Tech Office', rating: '4.9', leadTag: 'Verified Email' },
      { businessName: 'Brooklyn Volt Electric', address: '412 Lexington Ave', category: 'Electrician', rating: '4.9', leadTag: 'No Website' },
      { businessName: 'Hudson Dental Aesthetics', address: '575 Madison Ave', category: 'Clinic', rating: '4.8', leadTag: 'SEO 66/100' },
      { businessName: 'Bryant Park Roasters', address: '108 W 42nd St', category: 'Cafe', rating: '4.7', leadTag: 'Verified Email' },
      { businessName: 'Manhattan Air & HVAC', address: '220 E 44th St', category: 'HVAC', rating: '4.8', leadTag: 'No Website' },
      { businessName: 'The Mercer Grand Hotel', address: '490 Park Ave', category: 'Hotel', rating: '4.7', leadTag: 'Verified Email' },
      { businessName: 'Fifth Ave Atelier', address: '612 5th Ave', category: 'Retail', rating: '4.6', leadTag: 'SEO 59/100' },
      { businessName: 'Metro Plumbing Pros', address: '318 W 39th St', category: 'Plumber', rating: '4.9', leadTag: 'No Website' },
      { businessName: 'Harbor Law Partners', address: '200 Park Ave', category: 'Law Firm', rating: '4.8', leadTag: 'Verified Email' },
    ]),
  },
  {
    id: 'dubai',
    name: 'Downtown Dubai',
    country: 'UAE',
    lat: 25.2,
    lon: 55.27,
    headlineMetric: '892 Leads · 194 No Website',
    buildings: hydrateBuildings([
      { businessName: 'Marina Smile Dental', address: 'Sheikh Zayed Rd, Dubai', category: 'Clinic', rating: '4.9', leadTag: 'Verified Email' },
      { businessName: 'Oasis Cooling & HVAC', address: 'Business Bay Tower 4', category: 'HVAC', rating: '4.8', leadTag: 'No Website' },
      { businessName: 'Crescent Tech Ventures', address: 'DIFC Gate Village', category: 'Tech Office', rating: '4.9', leadTag: 'Verified Email' },
      { businessName: 'Saffron Specialty Cafe', address: 'Blvd Plaza, Downtown', category: 'Cafe', rating: '4.8', leadTag: 'SEO 68/100' },
      { businessName: 'Al Noor Luxury Hotel', address: 'Mohammed Bin Rashid Blvd', category: 'Hotel', rating: '4.7', leadTag: 'Verified Email' },
      { businessName: 'Emirates Roof & Cladding', address: 'Al Quoz Ind. 3', category: 'Contractor', rating: '4.7', leadTag: 'No Website' },
      { businessName: 'Gulf Precision Clinics', address: 'Jumeirah 1', category: 'Clinic', rating: '4.9', leadTag: 'SEO 74/100' },
      { businessName: 'Palm Boutique Retail', address: 'City Walk Blvd', category: 'Retail', rating: '4.6', leadTag: 'No Website' },
      { businessName: 'Desert Star Logistics', address: 'Business Bay South', category: 'Logistics', rating: '4.7', leadTag: 'Verified Email' },
    ]),
  },
];
