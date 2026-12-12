export type AppRoute = 'landing' | 'login' | 'dashboard' | 'pricing' | 'seo-audit' | 'seo-report' | 'contact';

export type LeadPriority = 'Critical' | 'High Priority' | 'Medium' | 'Low';

export type CheckStatus = 'Pass' | 'Warning' | 'Fail';

export interface TechnicalCheck {
  name: string;
  status: CheckStatus;
  suggestion: string;
}

export interface LocalSignal {
  name: string;
  status: CheckStatus;
}

export interface CompetitorRow {
  business: string;
  rating: string;
  reviews: number;
  seoScore: number;
  schema: 'Yes' | 'No';
  nap: 'Yes' | 'Partial' | 'No';
  tracking: string;
}

export interface PageSpeedMetrics {
  mobile: number;
  desktop: number;
  lcp: string;
  cls: string;
  inp: string;
  fcp: string;
  source?: string;
}

export interface PageRankMetrics {
  score: string;
  globalRank: string;
  source?: string;
}

export interface WorkQueueItem {
  checkKey: string;
  title: string;
  severity: 'Critical' | 'Warning' | 'Info';
  status: string;
  affectedCount: number;
  affectedUrls: string[];
  evidence: string;
  howToFix: string;
}

export interface SeoReportData {
  id: string;
  businessName: string;
  priority: LeadPriority;
  seoHealthScore: number | null;
  opportunityScore: number | null;
  grade: string;
  httpTtfb: string;
  wordCount: number;
  targetUrl: string;
  finalUrl: string;
  pageTitle: string;
  h1: string;
  location: string;
  phone: string;
  rating: string;
  reviewsCount: number;
  icebreakerHook: string;
  executiveSummary?: string;
  technicalChecks: TechnicalCheck[];
  localSignals: LocalSignal[];
  competitors: CompetitorRow[];
  pageSpeed?: PageSpeedMetrics;
  pageRank?: PageRankMetrics;
  pagesCrawled?: number;
  deepCrawlCompleted?: boolean;
  isJsRendered?: boolean;
  workQueue?: WorkQueueItem[];
  createdAt: string;
  depthMode?: 'quick' | 'deep';
  rawSeoReport?: Record<string, any>;
}

export interface WebsiteIntelData {
  status: 'matched' | 'uncertain' | 'unknown';
  websiteType: string;
  confidence: number;
  platform: string;
  signals: Record<string, any>;
  evidence: string[];
  checkedAt: string;
  isBonus: boolean;
}

export interface LeadItem {
  id: string;
  initials: string;
  tileBg: string;
  name: string;
  category: string;
  rating: string;
  reviewsCount: number;
  area: string;
  phone: string;
  noWebsite: boolean;
  websiteStatusLabel?: string;
  websiteUrl?: string;
  email: string | null;
  hot: boolean;
  seoScore: number | null;
  priority: LeadPriority;
  report?: SeoReportData;
  websiteIntel?: WebsiteIntelData;
}

export interface ScrapeJobSummary {
  id: string;
  prompt: string;
  locationLabel: string;
  totalLeads: number;
  noWebsiteCount: number;
  emailsFoundCount: number;
  accuracyPercent: number;
  createdAt: string;
  leads: LeadItem[];
}

export interface UserSession {
  name: string;
  agencyName: string;
  email: string;
  initials: string;
  plan: 'Starter' | 'Pro' | 'Premium';
  credits: number;
}
