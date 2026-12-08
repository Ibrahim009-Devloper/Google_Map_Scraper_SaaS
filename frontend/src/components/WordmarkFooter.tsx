import React from 'react';
import { LeadPulseWordmark } from './LeadPulseWordmark';

/**
 * Full-bleed LeadPulse wordmark band that sits directly above the footer on
 * every page. Mirrors the landing/contact footer wordmark exactly: same
 * component, same width, same top spacing, transparent cream background.
 */
export const WordmarkFooter: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div className={`relative z-10 w-full pt-6 overflow-hidden ${className}`.trim()}>
    <LeadPulseWordmark />
  </div>
);
