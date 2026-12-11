import React, { useState } from 'react';
import type { UserSession } from '../types';
import { apiFetch, extractApiError, readJson } from '../utils/api';

/** Monthly subscriptions plus the one-time (pay-once) purchase option. */
export type UpgradePlan = 'Starter' | 'Pro' | 'Premium' | 'OneTime';

/** Recurring plans only — what a user session can be set to. */
export type SubscriptionPlan = Exclude<UpgradePlan, 'OneTime'>;

/** Price for each plan — monthly subscriptions, and the one-time buy-in. */
export const PLAN_PRICE: Record<UpgradePlan, string> = {
  Starter: '$19',
  Pro: '$39',
  Premium: '$79',
  OneTime: '$300',
};

/** Billing period label shown next to the price everywhere. */
export const PLAN_PERIOD: Record<UpgradePlan, string> = {
  Starter: '/ month',
  Pro: '/ month',
  Premium: '/ month',
  OneTime: 'one-time',
};

/** Friendly name used in titles and invoice rows. */
export const PLAN_LABEL: Record<UpgradePlan, string> = {
  Starter: 'Starter',
  Pro: 'Pro',
  Premium: 'Premium',
  OneTime: 'One-Time Access',
};

/** Credits granted when a plan is activated. */
export const PLAN_CREDITS: Record<UpgradePlan, number> = {
  Starter: 5000,
  Pro: 15000,
  Premium: 100000,
  OneTime: 100000,
};

interface PaymentRequestModalProps {
  plan: UpgradePlan;
  session: UserSession | null;
  onClose: () => void;
  onToast: (message: string) => void;
  onPlanChange?: (plan: UpgradePlan) => void;
}

/**
 * Payment request modal with two modes:
 *  - Guest: plan selector (pre-selected) + name + email "Request Invoice" form.
 *  - Logged-in: 1-click confirmation showing the user's email, "Send Invoice".
 * Both submit to POST /api/payment-request (Supabase + Telegram on the server).
 */
export const PaymentRequestModal: React.FC<PaymentRequestModalProps> = ({
  plan,
  session,
  onClose,
  onToast,
  onPlanChange,
}) => {
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const [guestName, setGuestName] = useState(session ? session.name : '');
  const [guestEmail, setGuestEmail] = useState(session ? session.email : '');

  const requestEmail = session ? session.email : guestEmail.trim();
  const requestValid =
    /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(requestEmail) && (session || guestName.trim().length > 0);

  const handleRequestInvoice = async () => {
    const email = session ? session.email : guestEmail.trim();
    const name = session ? session.name : guestName.trim();
    if (!email) return;

    setSending(true);
    try {
      const res = await apiFetch('/api/payment-request', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          plan,
          name: name || undefined,
          email,
          userId: session ? session.email : undefined,
          source: session ? 'user' : 'guest',
        }),
      });
      const data = await readJson<Record<string, any>>(res, 'Could not send payment request');
      if (!res.ok || !data.ok) {
        throw new Error(extractApiError(data, 'Failed to send the invoice request.'));
      }
      setDone(true);
      onToast('Request sent — the invoice is on its way to your email!');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Request failed. Please try again.');
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-ink/40 backdrop-blur-xs flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="bg-card border border-hairline rounded-xl max-w-md w-full p-6 flex flex-col gap-4 shadow-xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={done ? 'Request received' : `Request LeadPulse ${plan}`}
      >
        {done ? (
          <div className="flex flex-col items-center gap-3 text-center">
            <span className="w-12 h-12 rounded-full bg-accent-green-bg text-accent-green flex items-center justify-center">
              <span className="material-symbols-outlined text-[26px]" aria-hidden="true">
                mark_email_read
              </span>
            </span>
            <h3 className="font-headline text-h2 text-ink">Request received!</h3>
            <p className="font-body text-body-md text-muted text-pretty">
              Thank you! A payment invoice is being emailed to you. Your account will be
              activated within 1–2 hours after the payment completes.
            </p>
            <button
              type="button"
              onClick={onClose}
              className="mt-1 px-6 py-2.5 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold cursor-pointer"
            >
              Close
            </button>
          </div>
        ) : session ? (
          <>
            <div className="flex items-center justify-between">
              <h3 className="font-headline text-h2 text-ink">Upgrade to {PLAN_LABEL[plan]}</h3>
              <button
                type="button"
                onClick={onClose}
                className="text-muted hover:text-ink cursor-pointer"
                aria-label="Close"
              >
                <span className="material-symbols-outlined text-[20px]">close</span>
              </button>
            </div>
            <p className="font-body text-body-md text-muted text-pretty">
              Do you want a payment invoice for{' '}
              <span className="font-semibold text-ink">LeadPulse {PLAN_LABEL[plan]}</span> sent to{' '}
              <span className="font-semibold text-ink break-all">{session.email}</span>?
            </p>
            <div className="p-4 rounded-md bg-page border border-hairline flex items-center justify-between">
              <span className="font-body text-body-sm font-semibold text-ink">LeadPulse {PLAN_LABEL[plan]}</span>
              <span className="flex items-baseline gap-1">
                <span className="font-mono text-card-title text-ink tabular-nums">{PLAN_PRICE[plan]}</span>
                <span className="font-body text-label-sm text-muted">{PLAN_PERIOD[plan]}</span>
              </span>
            </div>
            <div className="flex items-center justify-end gap-2.5 pt-1">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-full border border-hairline bg-page text-ink font-body text-body-sm font-semibold cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={sending}
                onClick={handleRequestInvoice}
                className="px-5 py-2 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold cursor-pointer disabled:opacity-60 inline-flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  {sending ? 'progress_activity' : 'send'}
                </span>
                <span>{sending ? 'Sending...' : 'Send Invoice'}</span>
              </button>
            </div>
          </>
        ) : (
          <>
            <div className="flex items-center justify-between">
              <h3 className="font-headline text-h2 text-ink">Get LeadPulse {PLAN_LABEL[plan]}</h3>
              <button
                type="button"
                onClick={onClose}
                className="text-muted hover:text-ink cursor-pointer"
                aria-label="Close"
              >
                <span className="material-symbols-outlined text-[20px]">close</span>
              </button>
            </div>
            <p className="font-body text-body-sm text-muted">
              Pick a plan and enter your name and email — we will send the payment invoice
              straight to your inbox.
            </p>
            <div className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="rq-plan" className="font-mono text-label-xs text-muted uppercase">
                  Plan
                </label>
                <div className="relative">
                  <select
                    id="rq-plan"
                    value={plan}
                    disabled={!onPlanChange}
                    onChange={(e) => onPlanChange?.(e.target.value as UpgradePlan)}
                    className="appearance-none w-full h-12 pl-4 pr-11 rounded-lg border border-hairline bg-page text-ink font-body text-body-sm font-medium cursor-pointer shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] transition-colors hover:border-taupe focus:border-brand-blue focus:outline-none focus:ring-2 focus:ring-brand-blue/15 disabled:opacity-70"
                  >
                    <option value="Starter">Starter — $19 / month</option>
                    <option value="Pro">Pro — $39 / month</option>
                    <option value="Premium">Premium — $79 / month</option>
                    <option value="OneTime">One-Time — $300 (12 months of updates)</option>
                  </select>
                  <span
                    className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 material-symbols-outlined text-[20px] text-muted"
                    aria-hidden="true"
                  >
                    expand_more
                  </span>
                </div>
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="rq-name" className="font-mono text-label-xs text-muted uppercase">
                  Your Name
                </label>
                <input
                  id="rq-name"
                  type="text"
                  value={guestName}
                  onChange={(e) => setGuestName(e.target.value)}
                  placeholder="e.g. Rakib Hasan"
                  className="h-12 px-4 rounded-lg border border-hairline bg-page text-ink font-body text-body-sm shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] transition-colors hover:border-taupe focus:border-brand-blue focus:outline-none focus:ring-2 focus:ring-brand-blue/15"
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="rq-email" className="font-mono text-label-xs text-muted uppercase">
                  Email (login + invoice)
                </label>
                <input
                  id="rq-email"
                  type="email"
                  value={guestEmail}
                  onChange={(e) => setGuestEmail(e.target.value)}
                  className="h-12 px-4 rounded-lg border border-hairline bg-page text-ink font-body text-body-sm shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] transition-colors hover:border-taupe focus:border-brand-blue focus:outline-none focus:ring-2 focus:ring-brand-blue/15"
                />
              </div>
            </div>
            <button
              type="button"
              disabled={sending || !requestValid}
              onClick={handleRequestInvoice}
              className="mt-1 w-full py-3 rounded-full brand-gradient-btn text-card font-body text-body-md font-semibold cursor-pointer hover:opacity-95 transition-opacity disabled:opacity-60 disabled:cursor-not-allowed inline-flex items-center justify-center gap-2"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                {sending ? 'progress_activity' : 'send'}
              </span>
              <span>{sending ? 'Sending...' : 'Request Invoice'}</span>
            </button>
            <p className="font-body text-label-sm text-muted text-center">
              You can log in with this email within 1–2 hours after the payment completes.
            </p>
          </>
        )}
      </div>
    </div>
  );
};
