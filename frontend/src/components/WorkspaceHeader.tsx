import React, { useState } from 'react';
import { AppRoute, UserSession } from '../types';

interface WorkspaceHeaderProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
  session: UserSession | null;
  credits: number;
  notifications: { id: string; title: string; time: string; unread: boolean }[];
  onMarkNotificationsRead: () => void;
  onSignOut: () => void;
}

export const WorkspaceHeader: React.FC<WorkspaceHeaderProps> = ({
  activeRoute,
  onNavigate,
  session,
  credits,
  notifications,
  onMarkNotificationsRead,
  onSignOut,
}) => {
  const [showNotifications, setShowNotifications] = useState(false);
  const [showProfileMenu, setShowProfileMenu] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const unreadCount = notifications.filter((n) => n.unread).length;
  const initials = session?.initials || 'IS';

  const navLinkClass = (isActive: boolean) =>
    `font-body text-body-md transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
      isActive ? 'font-semibold text-ink' : 'text-muted hover:text-ink'
    }`;

  return (
    <header className="sticky top-0 z-30 bg-card/90 backdrop-blur-md border-b border-hairline">
      <div className="max-w-[1180px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
        <div className="flex items-center gap-8">
          <button
            type="button"
            onClick={() => onNavigate('landing')}
            className="flex items-center gap-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue rounded-sm cursor-pointer shrink-0"
          >
            <span className="w-8 h-8 rounded-sm brand-gradient text-card flex items-center justify-center shrink-0">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path
                  d="M3 12H7.5L10.5 4.5L13.5 19.5L16.5 12H21"
                  stroke="currentColor"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </span>
            <span className="font-headline text-card-title text-ink whitespace-nowrap">LeadPulse</span>
          </button>

          <nav aria-label="Primary" className="hidden lg:flex items-center gap-6">
            <button
              type="button"
              onClick={() => onNavigate('dashboard', { section: 'top' })}
              className={navLinkClass(activeRoute === 'dashboard')}
            >
              Dashboard
            </button>
            <button
              type="button"
              onClick={() => onNavigate('dashboard', { section: 'leads' })}
              className={navLinkClass(false)}
            >
              Leads
            </button>
            {activeRoute === 'seo-report' ? (
              <button
                type="button"
                onClick={() => onNavigate('seo-report')}
                className={navLinkClass(true)}
              >
                SEO Report
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onNavigate('dashboard', { section: 'overview' })}
                className={navLinkClass(false)}
              >
                My Jobs
              </button>
            )}
            <button
              type="button"
              onClick={() => onNavigate('pricing')}
              className={navLinkClass(activeRoute === 'pricing')}
            >
              Pricing
            </button>
            <button
              type="button"
              onClick={() => onNavigate('seo-audit')}
              className={navLinkClass(activeRoute === 'seo-audit')}
            >
              SEO check
            </button>
          </nav>
        </div>

        <div className="flex items-center gap-2 sm:gap-2.5 shrink-0 relative">
          <span
            title="1 credit = 1 lead"
            className="hidden sm:inline-flex items-center px-2.5 sm:px-3 py-1.5 rounded-full bg-page border border-hairline font-mono text-[11px] sm:text-label-sm text-ink tabular-nums whitespace-nowrap"
          >
            {credits.toLocaleString()} credits
          </span>
          <button
            type="button"
            aria-label="Toggle workspace navigation"
            aria-expanded={mobileMenuOpen}
            onClick={() => {
              setMobileMenuOpen((v) => !v);
              setShowNotifications(false);
              setShowProfileMenu(false);
            }}
            className="lg:hidden w-9 h-9 rounded-full border border-hairline bg-card flex items-center justify-center text-ink cursor-pointer"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              {mobileMenuOpen ? (
                <path d="M6 6l12 12M18 6L6 18" />
              ) : (
                <path d="M4 7h16M4 12h16M4 17h16" />
              )}
            </svg>
          </button>

          {/* Notifications Bell */}
          <div className="relative">
            <button
              type="button"
              aria-label="Notifications"
              onClick={() => {
                setShowNotifications((prev) => !prev);
                setShowProfileMenu(false);
                if (!showNotifications && unreadCount > 0) {
                  onMarkNotificationsRead();
                }
              }}
              className="relative w-9 h-9 rounded-full border border-hairline bg-card flex items-center justify-center text-muted hover:text-ink transition-colors cursor-pointer"
            >
              <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
                notifications
              </span>
              {unreadCount > 0 && (
                <span className="w-2 h-2 rounded-full bg-live-red absolute top-2 right-2" />
              )}
            </button>

            {showNotifications && (
              <div className="absolute right-0 mt-2 w-[min(20rem,calc(100vw-2rem))] bg-card border border-hairline rounded-lg shadow-lg p-3 z-50 flex flex-col gap-2">
                <div className="flex items-center justify-between pb-2 border-b border-hairline">
                  <span className="font-body text-body-sm font-semibold text-ink">Notifications</span>
                  <button
                    type="button"
                    onClick={() => setShowNotifications(false)}
                    className="font-mono text-label-xs text-muted hover:text-ink cursor-pointer"
                  >
                    Close
                  </button>
                </div>
                {notifications.length === 0 ? (
                  <p className="font-body text-body-sm text-muted py-3 text-center">
                    No notifications yet.
                  </p>
                ) : (
                  <ul className="flex flex-col gap-2 max-h-60 overflow-y-auto">
                    {notifications.map((n) => (
                      <li
                        key={n.id}
                        className="p-2.5 rounded-md bg-page border border-hairline flex flex-col gap-0.5"
                      >
                        <span className="font-body text-body-sm text-ink">{n.title}</span>
                        <span className="font-mono text-label-xs text-muted">{n.time}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>

          {!session ? (
            <>
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'login' })}
                className="px-4 py-2 rounded-full bg-page border border-hairline text-ink font-body text-body-sm font-semibold hover:border-brand-blue transition-colors shrink-0 whitespace-nowrap cursor-pointer"
              >
                Log in
              </button>
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'signup' })}
                className="px-4 py-2 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold hover:opacity-95 transition-opacity shrink-0 whitespace-nowrap cursor-pointer"
              >
                Create an account
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => onNavigate('pricing')}
              className="px-4 py-2 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold hover:opacity-95 transition-opacity shrink-0 whitespace-nowrap cursor-pointer"
            >
              {session.plan === 'Starter' ? 'Upgrade plan' : 'Plans & billing'}
            </button>
          )}

          {/* Avatar / Account menu */}
          <div className="relative">
            <button
              type="button"
              onClick={() => {
                setShowProfileMenu((prev) => !prev);
                setShowNotifications(false);
              }}
              aria-label="Account menu"
              className="w-9 h-9 rounded-full bg-accent-blue-bg text-accent-blue font-headline text-label-sm flex items-center justify-center shrink-0 cursor-pointer hover:ring-2 hover:ring-brand-blue/40 transition-all"
            >
              {initials}
            </button>

            {showProfileMenu && (
              <div className="absolute right-0 mt-2 w-60 bg-card border border-hairline rounded-lg shadow-lg p-3 z-50 flex flex-col gap-2">
                <div className="pb-2 border-b border-hairline">
                  <p className="font-body text-body-sm font-semibold text-ink truncate">
                    {session ? session.name : 'Guest Workspace'}
                  </p>
                  <p className="font-mono text-label-xs text-muted truncate">
                    {session ? session.agencyName : 'Northbridge Digital'} · {session?.plan || 'Starter'}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setShowProfileMenu(false);
                    onNavigate('seo-audit');
                  }}
                  className="text-left px-2.5 py-1.5 rounded-sm font-body text-body-sm text-ink hover:bg-page cursor-pointer"
                >
                  Run an SEO check
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setShowProfileMenu(false);
                    onNavigate('landing');
                  }}
                  className="text-left px-2.5 py-1.5 rounded-sm font-body text-body-sm text-ink hover:bg-page cursor-pointer"
                >
                  View Landing Page
                </button>
                {session ? (
                  <button
                    type="button"
                    onClick={() => {
                      setShowProfileMenu(false);
                      onSignOut();
                    }}
                    className="text-left px-2.5 py-1.5 rounded-sm font-body text-body-sm text-accent-red hover:bg-accent-red-bg cursor-pointer"
                  >
                    Sign out
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      setShowProfileMenu(false);
                      onNavigate('login', { authMode: 'login' });
                    }}
                    className="text-left px-2.5 py-1.5 rounded-sm font-body text-body-sm text-accent-blue hover:bg-accent-blue-bg cursor-pointer"
                  >
                    Sign in to workspace
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {mobileMenuOpen && (
        <div className="lg:hidden border-t border-hairline bg-card px-4 py-3 flex flex-col gap-1.5">
          <div className="flex items-center justify-between pb-2 mb-1 border-b border-hairline sm:hidden">
            <span className="text-xs text-muted">Available credits</span>
            <span className="font-mono text-xs font-semibold text-ink tabular-nums">
              {credits.toLocaleString()} credits
            </span>
          </div>
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigate('dashboard', { section: 'top' });
            }}
            className={`text-left py-2 px-2 rounded-md text-sm cursor-pointer ${
              activeRoute === 'dashboard' ? 'font-semibold text-ink bg-page' : 'text-muted'
            }`}
          >
            Dashboard
          </button>
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigate('dashboard', { section: 'leads' });
            }}
            className="text-left py-2 px-2 rounded-md text-sm text-muted hover:text-ink cursor-pointer"
          >
            Leads
          </button>
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigate('dashboard', { section: 'overview' });
            }}
            className="text-left py-2 px-2 rounded-md text-sm text-muted hover:text-ink cursor-pointer"
          >
            My Jobs
          </button>
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigate('pricing');
            }}
            className={`text-left py-2 px-2 rounded-md text-sm cursor-pointer ${
              activeRoute === 'pricing' ? 'font-semibold text-ink bg-page' : 'text-muted'
            }`}
          >
            Pricing
          </button>
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onNavigate('seo-audit');
            }}
            className={`text-left py-2 px-2 rounded-md text-sm cursor-pointer ${
              activeRoute === 'seo-audit' ? 'font-semibold text-ink bg-page' : 'text-muted'
            }`}
          >
            SEO check
          </button>
        </div>
      )}
    </header>
  );
};
