import { LeadItem, ScrapeJobSummary, SeoReportData } from '../types';

export const DEFAULT_APEX_REPORT: SeoReportData = {
  id: 'report-apex-plumbing',
  businessName: 'Apex Plumbing and Heating',
  priority: 'High Priority',
  seoHealthScore: 78,
  opportunityScore: 84,
  grade: 'B-',
  httpTtfb: '200 · 0.8s',
  wordCount: 640,
  targetUrl: 'http://apexplumbing-eastlondon.co.uk',
  finalUrl: 'https://apexplumbing-eastlondon.co.uk/',
  pageTitle: 'Apex Plumbing & Heating | 24/7 Emergency Plumbers East London',
  h1: 'Trusted Emergency Plumbers in East London',
  location: 'East London',
  phone: '+44 20 7946 0192',
  rating: '4.9',
  reviewsCount: 184,
  icebreakerHook:
    '"Hi Apex Plumbing team — saw your 4.9-star East London reviews, but noticed your site is missing a meta description, LocalBusiness schema, and GA4 tracking. Fixing those 3 gaps usually lifts local map-pack calls fast — want me to send the 2-minute breakdown?"',
  executiveSummary:
    'Apex Plumbing and Heating enjoys strong local trust (4.9 stars across 184 reviews), yet technical omissions in Meta Description, LocalBusiness JSON-LD, and conversion tracking are capping organic visibility. Resolving these critical gaps alongside image alt attributes provides an immediate path to top-3 East London map-pack rankings.',
  technicalChecks: [
    {
      name: 'SSL & HTTPS Redirect',
      status: 'Pass',
      suggestion: 'Fix Suggestion: Valid TLS certificate active; keep 301 redirect enforced.',
    },
    {
      name: 'Server Response TTFB',
      status: 'Pass',
      suggestion: 'Fix Suggestion: 0.8s TTFB is healthy; enable page caching for peak hours.',
    },
    {
      name: 'Meta Robots',
      status: 'Pass',
      suggestion: 'Fix Suggestion: Page is indexable with index, follow directive.',
    },
    {
      name: 'Canonical Tag',
      status: 'Warning',
      suggestion: 'Fix Suggestion: Add explicit self-referencing rel="canonical" URL.',
    },
    {
      name: 'Robots.txt & XML Sitemap',
      status: 'Warning',
      suggestion: 'Fix Suggestion: Reference /sitemap_index.xml inside robots.txt.',
    },
    {
      name: 'Title Tag',
      status: 'Pass',
      suggestion: 'Fix Suggestion: 61 chars with primary trade and East London keyword.',
    },
    {
      name: 'Meta Description',
      status: 'Fail',
      suggestion: 'Fix Suggestion: Add a 145-character meta description with phone CTA.',
    },
    {
      name: 'H1 Tag',
      status: 'Pass',
      suggestion: 'Fix Suggestion: Single clear H1 found above the fold.',
    },
    {
      name: 'Heading Hierarchy',
      status: 'Warning',
      suggestion: 'Fix Suggestion: Replace skipped H4 subheadings with sequential H2/H3 tags.',
    },
    {
      name: 'Word Count',
      status: 'Warning',
      suggestion: 'Fix Suggestion: Expand homepage copy from 640 to 900+ words with service FAQs.',
    },
    {
      name: 'Image Alt Text',
      status: 'Fail',
      suggestion: 'Fix Suggestion: 6 of 9 service images are missing descriptive alt attributes.',
    },
    {
      name: 'Social / OpenGraph Tags',
      status: 'Fail',
      suggestion: 'Fix Suggestion: Add og:title, og:description, and og:image for link previews.',
    },
    {
      name: 'Mobile Friendly Viewport',
      status: 'Pass',
      suggestion: 'Fix Suggestion: Responsive viewport meta tag configured properly.',
    },
  ],
  localSignals: [
    { name: 'Local Keywords', status: 'Pass' },
    { name: 'LocalBusiness Schema / JSON-LD', status: 'Fail' },
    { name: 'NAP Consistency', status: 'Warning' },
    { name: 'Google Maps Embed', status: 'Fail' },
    { name: 'GBP Category Alignment', status: 'Pass' },
    { name: 'Ads & Tracking Tags (GA4, GTM, Meta Pixel)', status: 'Fail' },
    { name: 'Inner Pages & Freshness', status: 'Warning' },
  ],
  competitors: [
    {
      business: 'Thames Flow',
      rating: '4.8',
      reviews: 214,
      seoScore: 86,
      schema: 'Yes',
      nap: 'Yes',
      tracking: 'GA4',
    },
    {
      business: 'EastEnd Pipes',
      rating: '4.6',
      reviews: 148,
      seoScore: 71,
      schema: 'Yes',
      nap: 'Partial',
      tracking: 'GTM',
    },
    {
      business: 'Hackney Boilers',
      rating: '4.5',
      reviews: 92,
      seoScore: 48,
      schema: 'No',
      nap: 'No',
      tracking: 'None',
    },
  ],
  createdAt: new Date().toISOString(),
  depthMode: 'quick',
};

export function buildReportForLead(lead: LeadItem): SeoReportData {
  if (lead.report) return lead.report;
  if (lead.name === 'Apex Plumbing and Heating') {
    return DEFAULT_APEX_REPORT;
  }

  const slug = lead.name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '')
    .slice(0, 22);
  const domain = lead.websiteUrl
    ? lead.websiteUrl.replace(/^https?:\/\//, '').replace(/\/$/, '')
    : `${slug}.co.uk`;
  const targetUrl = lead.noWebsite ? `https://${domain} (No live website)` : `https://${domain}`;
  const score = lead.seoScore || (lead.noWebsite ? 34 : 74);
  const opportunity = lead.noWebsite ? 94 : Math.min(96, 100 - score + 62);
  const grade = score >= 85 ? 'A' : score >= 75 ? 'B' : score >= 60 ? 'C' : score >= 45 ? 'D' : 'F';

  return {
    id: `report-${lead.id}`,
    businessName: lead.name,
    priority: lead.priority,
    seoHealthScore: score,
    opportunityScore: opportunity,
    grade,
    httpTtfb: lead.noWebsite ? 'N/A · No Site' : '200 · 0.9s',
    wordCount: lead.noWebsite ? 0 : 520,
    targetUrl,
    finalUrl: lead.noWebsite ? 'No active domain detected' : `https://${domain}/`,
    pageTitle: lead.noWebsite
      ? 'No Website Detected — Google Maps Profile Only'
      : `${lead.name} | ${lead.category} in ${lead.area}`,
    h1: lead.noWebsite ? 'Missing (No Website)' : `Local ${lead.category} Specialists in ${lead.area}`,
    location: lead.area,
    phone: lead.phone,
    rating: lead.rating,
    reviewsCount: lead.reviewsCount || 112,
    icebreakerHook: lead.noWebsite
      ? `"Hi ${lead.name} team — saw your ${lead.rating}-star rating in ${lead.area}, but noticed you don't have a website linked on Google Maps yet. Businesses in your area with a fast local landing page capture 2–3x more quote calls — want me to mock up a preview for you?"`
      : `"Hi ${lead.name} team — saw your strong ${lead.rating}-star ${lead.area} reviews, and spotted a few quick technical SEO & LocalBusiness schema gaps on ${domain}. Fixing those usually boosts map-pack calls within 30 days — want the quick 2-minute breakdown?"`,
    executiveSummary: lead.noWebsite
      ? `${lead.name} maintains a strong ${lead.rating}-star reputation in ${lead.area} without an active website. Launching a fast mobile-first service site with LocalBusiness schema and direct call CTAs represents a high-converting opportunity.`
      : `${lead.name} scores ${score}/100 on technical health. Addressing missing LocalBusiness JSON-LD, meta descriptions, and analytics tracking will significantly strengthen their ${lead.area} visibility.`,
    technicalChecks: DEFAULT_APEX_REPORT.technicalChecks.map((check, i) => {
      if (lead.noWebsite) {
        return {
          ...check,
          status: i === 12 ? 'Warning' : 'Fail',
          suggestion: `Fix Suggestion: Launch a clean mobile-first site for ${lead.name} with ${check.name.toLowerCase()} configured.`,
        };
      }
      return check;
    }),
    localSignals: DEFAULT_APEX_REPORT.localSignals.map((sig, i) => {
      if (lead.noWebsite && i > 0) {
        return { ...sig, status: 'Fail' };
      }
      return sig;
    }),
    competitors: DEFAULT_APEX_REPORT.competitors,
    createdAt: new Date().toISOString(),
    depthMode: 'quick',
  };
}

export const INITIAL_LEADS: LeadItem[] = [
  {
    id: 'lead-1',
    initials: 'AP',
    tileBg: 'bg-accent-blue-bg text-accent-blue',
    name: 'Apex Plumbing and Heating',
    category: 'Plumber',
    rating: '4.9',
    reviewsCount: 184,
    area: 'East London',
    phone: '+44 20 7946 0192',
    noWebsite: true,
    email: 'dispatch@apexplumbing-eastlondon.co.uk',
    hot: true,
    seoScore: 78,
    priority: 'High Priority',
    report: DEFAULT_APEX_REPORT,
  },
  {
    id: 'lead-2',
    initials: 'BS',
    tileBg: 'bg-accent-amber-bg text-accent-amber',
    name: 'BrightSpark Electrical Ltd',
    category: 'Electrician',
    rating: '4.7',
    reviewsCount: 129,
    area: 'Stratford',
    phone: '+44 20 7946 0441',
    noWebsite: false,
    websiteUrl: 'https://brightspark.co.uk',
    email: 'hello@brightspark.co.uk',
    hot: false,
    seoScore: 81,
    priority: 'Medium',
  },
  {
    id: 'lead-3',
    initials: 'SR',
    tileBg: 'bg-accent-red-bg text-accent-red',
    name: 'Summit Roofing Co.',
    category: 'Roofer',
    rating: '4.8',
    reviewsCount: 96,
    area: 'Hackney',
    phone: '+44 20 7946 0815',
    noWebsite: true,
    email: 'info@summitroofing.uk',
    hot: true,
    seoScore: 34,
    priority: 'Critical',
  },
  {
    id: 'lead-4',
    initials: 'PD',
    tileBg: 'bg-accent-green-bg text-accent-green',
    name: 'Pearl Dental Studio',
    category: 'Dentist',
    rating: '4.6',
    reviewsCount: 215,
    area: 'Canary Wharf',
    phone: '+44 20 7946 0320',
    noWebsite: false,
    websiteUrl: 'https://pearldental.co.uk',
    email: 'care@pearldental.co.uk',
    hot: true,
    seoScore: 69,
    priority: 'High Priority',
  },
  {
    id: 'lead-5',
    initials: 'FN',
    tileBg: 'bg-accent-blue-bg text-accent-blue',
    name: 'FreshNest Cleaning Services',
    category: 'Cleaner',
    rating: '4.5',
    reviewsCount: 74,
    area: 'Bow',
    phone: '+44 20 7946 0678',
    noWebsite: true,
    email: null,
    hot: true,
    seoScore: 31,
    priority: 'Critical',
  },
  {
    id: 'lead-6',
    initials: 'CF',
    tileBg: 'bg-accent-amber-bg text-accent-amber',
    name: 'CityFlow HVAC Engineers',
    category: 'HVAC',
    rating: '4.8',
    reviewsCount: 142,
    area: 'Mile End',
    phone: '+44 20 7946 0904',
    noWebsite: false,
    websiteUrl: 'https://cityflowhvac.uk',
    email: 'dispatch@cityflowhvac.uk',
    hot: false,
    seoScore: 84,
    priority: 'Low',
  },
];

export const EXTRA_PREVIEW_LEADS: LeadItem[] = [
  {
    id: 'lead-7',
    initials: 'TB',
    tileBg: 'bg-accent-green-bg text-accent-green',
    name: 'Tower Bridge Boiler Care',
    category: 'Plumber',
    rating: '4.8',
    reviewsCount: 118,
    area: 'Bethnal Green',
    phone: '+44 20 7946 0512',
    noWebsite: true,
    email: 'service@towerbridgeboilers.co.uk',
    hot: true,
    seoScore: 36,
    priority: 'Critical',
  },
  {
    id: 'lead-8',
    initials: 'EL',
    tileBg: 'bg-accent-blue-bg text-accent-blue',
    name: 'EastLine Drain & Pipe Ltd',
    category: 'Plumber',
    rating: '4.6',
    reviewsCount: 63,
    area: 'Walthamstow',
    phone: '+44 20 7946 0731',
    noWebsite: false,
    websiteUrl: 'https://eastlinedrains.co.uk',
    email: 'bookings@eastlinedrains.co.uk',
    hot: false,
    seoScore: 72,
    priority: 'Medium',
  },
  {
    id: 'lead-9',
    initials: 'VH',
    tileBg: 'bg-accent-red-bg text-accent-red',
    name: 'Victoria Park Heating',
    category: 'Plumber',
    rating: '4.9',
    reviewsCount: 152,
    area: 'Victoria Park',
    phone: '+44 20 7946 0889',
    noWebsite: true,
    email: 'hello@vpheating.uk',
    hot: true,
    seoScore: 39,
    priority: 'High Priority',
  },
];

export const INITIAL_JOB: ScrapeJobSummary = {
  id: 'job-default-eastlondon',
  prompt: 'Plumbers in East London with no website',
  locationLabel: 'Plumbers, East London',
  totalLeads: 1248,
  noWebsiteCount: 386,
  emailsFoundCount: 642,
  accuracyPercent: 88,
  createdAt: new Date().toISOString(),
  leads: INITIAL_LEADS,
};
