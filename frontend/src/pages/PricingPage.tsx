import React, { useCallback, useState } from 'react';
import type { AppRoute, UserSession } from '../types';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { WordmarkFooter } from '../components/WordmarkFooter';
import { PaymentRequestModal, PLAN_PRICE, PLAN_PERIOD, PLAN_CREDITS } from '../components/PaymentRequestModal';
import type { UpgradePlan, SubscriptionPlan } from '../components/PaymentRequestModal';
import { copy, copyList, type SiteContentProps } from '../utils/siteContent';

interface PricingPageProps extends SiteContentProps {
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
  session: UserSession | null;
  credits: number;
  notifications: { id: string; title: string; time: string; unread: boolean }[];
  onMarkNotificationsRead: () => void;
  onSignOut: () => void;
  onUpgradePlan: (plan: SubscriptionPlan, bonusCredits: number) => void;
  onToast: (message: string) => void;
  siteContent: Record<string, string | boolean>;
}

interface PlanDefinition {
  id: UpgradePlan;
  name?: string;
  price?: string;
  period?: string;
  tagline: string;
  creditsLabel: string;
  features: string[];
  cta: string;
  highlight?: boolean;
  badge?: string;
}

const PLANS: PlanDefinition[] = [
  {
    id: 'Starter',
    tagline: 'For solo operators testing the waters.',
    creditsLabel: '5,000 credits / month',
    features: [
      'Google Maps lead extraction',
      'Emails & phone numbers',
      'Basic website scan',
      'CSV export',
      'White-label PDF reports (your logo, your brand)',
      'Duplicate & junk filtering',
      'Email support',
    ],
    cta: 'Choose Starter',
  },
  {
    id: 'Pro',
    tagline: 'For freelancers who pitch every week.',
    creditsLabel: '15,000 credits / month',
    highlight: true,
    badge: 'Most popular',
    features: [
      'Everything in Starter',
      'Deep website & CMS scanner',
      'Verified public email finder',
      'Automated SEO health scoring',
      'Formatted Excel & ready-to-send report templates',
      'Priority email support',
    ],
    cta: 'Choose Pro',
  },
  {
    id: 'Premium',
    tagline: 'For agencies running several clients.',
    creditsLabel: 'Unlimited credits (fair use)',
    features: [
      'Everything in Pro',
      '3 team seats included',
      'Priority workers & faster runs',
      'Custom export templates',
      'Dedicated onboarding call',
      'Invoice & VAT-ready receipts',
    ],
    cta: 'Choose Premium',
  },
];

export const PricingPage: React.FC<PricingPageProps> = ({
  onNavigate,
  session,
  credits,
  notifications,
  onMarkNotificationsRead,
  onSignOut,
  onUpgradePlan,
  onToast,
  siteContent,
}) => {
  const t = (key: string, fallback: string) => copy(siteContent, key, fallback);
  // Plan names/features stay editable from the admin console; ids and the
  // credit numbers used for billing always come from the shipped defaults.
  const plans: PlanDefinition[] = PLANS.map((plan, idx) => {
    const slug = ['starter', 'pro', 'premium'][idx];
    return {
      ...plan,
      id: plan.id,
      name: t(`plan_${slug}_name`, plan.id),
      tagline: t(`plan_${slug}_tagline`, plan.tagline),
      creditsLabel: t(`plan_${slug}_credits`, plan.creditsLabel),
      price: t(`plan_${slug}_price`, PLAN_PRICE[plan.id]),
      period: t(`plan_${slug}_period`, PLAN_PERIOD[plan.id]),
      cta: t(`plan_${slug}_cta`, plan.cta),
      badge: plan.badge ? t(`plan_${slug}_badge`, plan.badge) : plan.badge,
      features: copyList(siteContent, `plan_${slug}_features`, plan.features),
    };
  });
  const [checkoutPlan, setCheckoutPlan] = useState<UpgradePlan | null>(null);
  const closeCheckout = useCallback(() => setCheckoutPlan(null), []);

  return (
    <div className="bg-page text-ink font-body antialiased min-h-screen flex flex-col">
      <WorkspaceHeader
        activeRoute="pricing"
        onNavigate={onNavigate}
        session={session}
        credits={credits}
        notifications={notifications}
        onMarkNotificationsRead={onMarkNotificationsRead}
        onSignOut={onSignOut}
      />

      <main className="flex-1 w-full max-w-[1180px] mx-auto px-6 py-12 flex flex-col gap-8">
        {/* Page intro */}
        <header className="flex flex-col gap-3">
          <span className="inline-flex self-start px-3 py-1 rounded-full bg-brand-green/15 text-brand-green font-mono text-label-xs">
            PRICING
          </span>
          <h1 className="font-headline text-h2-serif text-ink text-balance max-w-3xl">
            {t('pricing_title', 'Simple monthly pricing. Scale as you grow.')}
          </h1>
          <p className="font-body text-body-lg text-muted max-w-2xl">
            {t(
              'pricing_intro',
              'Pick a plan that fits your pipeline. Every plan is measured in credits — 1 credit = 1 lead. We email your invoice right away; your workspace activates within 1–2 hours of payment.'
            )}
          </p>
        </header>

        {/* Three monthly plans */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-stretch">
          {plans.map((plan) => {
            const featured = Boolean(plan.highlight);
            return (
              <article
                key={plan.id}
                className={`relative h-full rounded-xl p-6 flex flex-col gap-5 border ${
                  featured
                    ? 'pro-gradient border-transparent text-pro-ink shadow-[0_18px_44px_rgba(15,23,42,0.18)]'
                    : 'bg-card border-hairline text-ink'
                }`}
              >
                <div className="flex flex-col gap-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3
                      className={`font-headline text-card-title ${featured ? 'text-pro-ink' : 'text-ink'}`}
                    >
                      {plan.name || plan.id}
                    </h3>
                    {plan.badge && (
                      <span className="px-2.5 py-1 rounded-full bg-brand-green text-[#08121C] font-mono text-label-xs font-semibold uppercase whitespace-nowrap shadow-[0_2px_10px_rgba(11,176,123,0.35)]">
                        {plan.badge}
                      </span>
                    )}
                  </div>

                  <div className="flex items-baseline gap-1.5">
                    <span
                      className={`font-mono text-stat tabular-nums ${featured ? 'text-pro-ink' : 'text-ink'}`}
                    >
                      {plan.price || PLAN_PRICE[plan.id]}
                    </span>
                    <span
                      className={`font-body text-body-sm ${featured ? 'text-pro-muted' : 'text-muted'}`}
                    >
                      {plan.period || PLAN_PERIOD[plan.id]}
                    </span>
                  </div>

                  <p
                    className={`font-body text-body-sm ${featured ? 'text-pro-muted' : 'text-muted'}`}
                  >
                    {plan.tagline}
                  </p>

                  <span
                    className={`inline-flex self-start items-center gap-1.5 px-2.5 py-1 rounded-full font-mono text-label-xs ${
                      featured
                        ? 'bg-white/10 text-pro-ink'
                        : 'bg-page border border-hairline text-muted'
                    }`}
                  >
                    <span className="material-symbols-outlined text-[14px]" aria-hidden="true">
                      bolt
                    </span>
                    {plan.creditsLabel}
                  </span>
                </div>

                <ul
                  className={`flex flex-col gap-2.5 border-t pt-4 flex-1 ${
                    featured ? 'border-white/12' : 'border-hairline'
                  }`}
                >
                  {plan.features.map((feature) => (
                    <li
                      key={feature}
                      className={`flex items-start gap-2.5 font-body text-body-sm ${
                        featured ? 'text-pro-ink' : 'text-ink'
                      }`}
                    >
                      <span
                        className="material-symbols-outlined text-[16px] mt-px text-brand-green"
                        aria-hidden="true"
                      >
                        check_circle
                      </span>
                      <span>{feature}</span>
                    </li>
                  ))}
                </ul>

                <div className="flex flex-col gap-2">
                  <button
                    type="button"
                    onClick={() => setCheckoutPlan(plan.id)}
                    className={`w-full py-3 rounded-full font-body text-body-sm font-semibold cursor-pointer transition-opacity hover:opacity-95 ${
                      featured
                        ? 'brand-gradient-btn text-card'
                        : 'border border-hairline bg-page text-ink hover:border-brand-blue'
                    }`}
                  >
                    {plan.cta}
                  </button>
                  {plan.id === 'Starter' && (
                    <button
                      type="button"
                      onClick={() => {
                        onUpgradePlan('Starter', PLAN_CREDITS.Starter);
                        onToast('7-day Starter trial active — 5,000 credits ready in your workspace');
                      }}
                      className="font-body text-label-sm text-muted hover:text-ink underline-offset-4 hover:underline cursor-pointer bg-transparent"
                    >
                      or try it free for 7 days
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>

        {/* One-time buy-in */}
        <div className="rounded-xl border border-hairline bg-card p-6 md:p-7 flex flex-col md:flex-row md:items-center gap-6 md:gap-8">
          <div className="flex-1 flex flex-col gap-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-label-xs text-brand-green">
              <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                workspace_premium
              </span>
              {t('onetime_badge', 'ONE-TIME ACCESS')}
            </span>
            <h2 className="font-headline text-h2 text-ink">
              {t('onetime_title', 'Prefer to pay once? Own it for good.')}
            </h2>
            <p className="font-body text-body-sm text-muted max-w-xl text-pretty">
              {t(
                'onetime_body',
                'A single payment of $300 unlocks every Premium feature and includes 12 months of updates — no monthly billing, and no renewal until you decide to.'
              )}
            </p>
            <ul className="flex flex-wrap gap-x-5 gap-y-1.5 pt-1">
              {['All Premium features', '12 months of updates', 'No monthly billing'].map((item) => (
                <li
                  key={item}
                  className="inline-flex items-center gap-1.5 font-body text-label-sm text-ink"
                >
                  <span
                    className="material-symbols-outlined text-[15px] text-brand-green"
                    aria-hidden="true"
                  >
                    check_circle
                  </span>
                  {item}
                </li>
              ))}
            </ul>
          </div>

          <div className="flex flex-col gap-3 md:items-end shrink-0">
            <div className="flex items-baseline gap-1.5">
              <span className="font-mono text-stat text-ink tabular-nums">{t('onetime_price', '$300')}</span>
              <span className="font-body text-body-sm text-muted">one-time</span>
            </div>
            <button
              type="button"
              onClick={() => setCheckoutPlan('OneTime')}
              className="px-7 py-3 rounded-full bg-olive-btn text-cream-light font-body text-body-sm font-semibold cursor-pointer transition-opacity hover:opacity-92"
            >
              {t('onetime_cta', 'Buy once — $300')}
            </button>
          </div>
        </div>

        {/* Billing notes */}
        <p className="font-body text-body-sm text-muted text-center max-w-2xl mx-auto">
          Monthly plans are billed in USD and can be cancelled anytime. Prefer paying once? The
          one-time option is $300 with 12 months of updates. Invoices are issued manually — your
          account activates within 1–2 hours of payment.
        </p>

        {/* Assurance strip */}
        <div className="flex flex-wrap items-center justify-center gap-x-8 gap-y-2 py-3 border-t border-hairline">
          {[
            ['verified_user', 'Secure manual invoice process'],
            ['schedule', 'Account active within 1–2 hours'],
            ['support_agent', 'Email support'],
          ].map(([icon, label]) => (
            <span key={label} className="inline-flex items-center gap-2 font-body text-body-sm text-muted">
              <span className="material-symbols-outlined text-[18px] text-brand-green" aria-hidden="true">
                {icon}
              </span>
              {label}
            </span>
          ))}
        </div>
      </main>

      {/* Footer */}
      {/* Full-width wordmark band above the footer */}
      <WordmarkFooter />

      <footer className="border-t border-hairline bg-card">
        <div className="max-w-[1180px] mx-auto px-6 py-6 flex flex-wrap items-center justify-between gap-4">
          <p className="font-body text-body-sm text-muted">
            {t('brand_name', 'LeadPulse')} — {t('site_tagline', 'Google Maps lead generation, website scans and SEO audits.')}
          </p>
          <nav aria-label="Pricing footer" className="flex items-center gap-6">
            <button
              type="button"
              onClick={() => (session ? onNavigate('dashboard') : onNavigate('landing'))}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              {session ? 'Back to Dashboard' : 'Back to Home'}
            </button>
            <button
              type="button"
              onClick={() => onNavigate('contact')}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Contact
            </button>
          </nav>
        </div>
      </footer>

      {checkoutPlan && (
        <PaymentRequestModal
          plan={checkoutPlan}
          session={session}
          onClose={closeCheckout}
          onToast={onToast}
          onPlanChange={setCheckoutPlan}
        />
      )}
    </div>
  );
};
