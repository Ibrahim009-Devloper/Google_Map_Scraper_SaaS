import React from 'react';
import {
  Blocks,
  FileSpreadsheet,
  Globe,
  ShieldCheck,
  ShoppingBag,
  Zap,
} from 'lucide-react';
import { copy, type SiteContentProps } from '../utils/siteContent';

interface ProofItem {
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  label: string;
  line: string;
}

const PROOF_ITEMS: ProofItem[] = [
  {
    icon: Globe,
    label: 'Social links included',
    line: "Facebook, Instagram and LinkedIn profiles pulled from each business's own website, ready for DM outreach.",
  },
  {
    icon: Blocks,
    label: 'What each site is built on',
    line: 'See whether a website runs on Shopify, WordPress, WooCommerce and more.',
  },
  {
    icon: ShoppingBag,
    label: 'Order & booking links',
    line: 'Order and booking links pulled from each website, so you know who already sells online.',
  },
  {
    icon: FileSpreadsheet,
    label: 'Excel report you can use',
    line: 'One workbook with your leads, a prioritised list of website fixes and pitch ideas for each business.',
  },
  {
    icon: ShieldCheck,
    label: 'No fake leads',
    line: 'If only 13 businesses match, you get 13. A nonsense prompt costs you nothing.',
  },
  {
    icon: Zap,
    label: 'Fast',
    line: '500 leads in about 90 seconds.',
  },
];

export const ProofGrid: React.FC<SiteContentProps> = ({ siteContent = {} }) => {
  return (
    <section
      id="proof-grid"
      aria-label="Everything included in every run"
      className="relative z-10 w-full max-w-[1160px] mx-auto px-6 sm:px-10 py-20"
    >
      <div className="flex flex-col items-center gap-3 text-center">
        <p className="font-sans text-label-xs uppercase tracking-[0.16em] text-muted">
          Everything in every run
        </p>
        <h2 className="font-serif text-h2-serif text-ink text-balance max-w-[22ch]">
          Small details, big pitches.
        </h2>
      </div>

      <div className="mt-10 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-5">
        {PROOF_ITEMS.map(({ icon: Icon, label, line }, idx) => {
          // Headline stays fixed; each card's label + line can be edited in admin.
          const cardLabel = copy(siteContent, `proof_${idx + 1}_label`, label);
          const cardLine = copy(siteContent, `proof_${idx + 1}_line`, line);
          return (
            <article
              key={label}
              className="bg-cream-light border border-hairline rounded-card p-6 flex flex-col gap-3 shadow-[0_6px_22px_rgba(43,38,30,0.05)]"
            >
              <span className="w-9 h-9 rounded-full bg-cream border border-hairline text-ink flex items-center justify-center shrink-0">
                <Icon className="w-[18px] h-[18px]" strokeWidth={1.7} />
              </span>
              <h3 className="font-sans text-card-title text-ink">{cardLabel}</h3>
              <p className="font-sans text-body-sm text-[#4A4235] text-pretty">{cardLine}</p>
            </article>
          );
        })}
      </div>
    </section>
  );
};
