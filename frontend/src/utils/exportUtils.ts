import { LeadItem, SeoReportData } from '../types';

const CLEAN_INTL_PHONE_RE = /^\+\d[\d\s().-]+$/;

function csvSafeCell(value: string): string {
  const s = String(value ?? '');
  const isCleanPhone = CLEAN_INTL_PHONE_RE.test(s);
  const safe = !isCleanPhone && /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
  const clean = safe.replace(/"/g, '""');
  return /[",\n]/.test(clean) ? `"${clean}"` : clean;
}

function activeSignalsSummary(signals?: Record<string, any>): string {
  if (!signals || typeof signals !== 'object') return '';
  return Object.entries(signals)
    .filter(([, v]) => v === true)
    .map(([k]) => k)
    .slice(0, 10)
    .join('; ');
}

export function exportLeadsToCsv(leads: LeadItem[], filename = 'leadpulse-leads.csv'): void {
  const hasIntel = leads.some((l) => Boolean(l.websiteIntel));
  const hasSeo = leads.some((l) => l.seoScore !== null && l.seoScore !== undefined);
  const headers = [
    'Business Name',
    'Category',
    'Area',
    'Google Rating',
    'Reviews',
    'Phone',
    'Email',
    'Website Status',
    'Website URL',
    ...(hasSeo ? ['SEO Score'] : []),
    'Priority',
    'Hot Lead',
    ...(hasIntel
      ? ['Intel Status', 'Website Type', 'Intel Confidence', 'Platform', 'Key Signals', 'Intel Evidence', 'Intel Checked At']
      : []),
  ];

  const rows = leads.map((lead) => [
    lead.name,
    lead.category,
    lead.area,
    lead.rating,
    String(lead.reviewsCount ?? ''),
    lead.phone,
    lead.email ?? '',
    lead.websiteStatusLabel || (lead.noWebsite ? 'NO WEBSITE' : 'Has Website'),
    lead.websiteUrl ?? '',
    ...(hasSeo ? [lead.seoScore !== null && lead.seoScore !== undefined ? String(lead.seoScore) : 'N/A'] : []),
    lead.priority,
    lead.hot ? 'Yes' : 'No',
    ...(hasIntel
      ? [
          lead.websiteIntel ? lead.websiteIntel.status.toUpperCase() : '',
          lead.websiteIntel?.websiteType ?? '',
          lead.websiteIntel ? String(lead.websiteIntel.confidence) : '',
          lead.websiteIntel?.platform ?? '',
          activeSignalsSummary(lead.websiteIntel?.signals),
          lead.websiteIntel?.evidence.slice(0, 5).join('; ') ?? '',
          lead.websiteIntel?.checkedAt ?? '',
        ]
      : []),
  ]);

  const csvContent =
    '\ufeff' + [headers, ...rows].map((row) => row.map((cell) => csvSafeCell(String(cell))).join(',')).join('\n') + '\n';

  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export async function exportLeadsToXlsx(leads: LeadItem[], filename = 'leadpulse-leads.xlsx'): Promise<void> {
  const XLSX = await import('xlsx');
  const hasIntel = leads.some((l) => Boolean(l.websiteIntel));
  const hasSeo = leads.some((l) => l.seoScore !== null && l.seoScore !== undefined);
  const worksheetData = leads.map((lead) => ({
    'Business Name': lead.name,
    Category: lead.category,
    Area: lead.area,
    Rating: Number(lead.rating) || lead.rating,
    Reviews: lead.reviewsCount,
    Phone: lead.phone,
    Email: lead.email ?? '—',
    'Website Status': lead.websiteStatusLabel || (lead.noWebsite ? 'No Website' : 'Has Website'),
    'Website URL': lead.websiteUrl ?? '—',
    ...(hasSeo ? { 'SEO Score': lead.seoScore !== null && lead.seoScore !== undefined ? lead.seoScore : 'N/A' } : {}),
    Priority: lead.priority,
    'Hot Lead': lead.hot ? 'Yes' : 'No',
    ...(hasIntel
      ? {
          'Intel Status': lead.websiteIntel ? lead.websiteIntel.status.toUpperCase() : '',
          'Website Type': lead.websiteIntel?.websiteType ?? '',
          'Intel Confidence': lead.websiteIntel ? lead.websiteIntel.confidence : '',
          Platform: lead.websiteIntel?.platform ?? '',
          'Key Signals': activeSignalsSummary(lead.websiteIntel?.signals),
          'Intel Evidence': lead.websiteIntel?.evidence.slice(0, 5).join('; ') ?? '',
          'Intel Checked At': lead.websiteIntel?.checkedAt ?? '',
        }
      : {}),
  }));

  const worksheet = XLSX.utils.json_to_sheet(worksheetData);
  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, worksheet, 'Leads');
  XLSX.writeFile(workbook, filename);
}

export async function downloadWhiteLabelPdf(
  report: SeoReportData,
  agencyName = 'Northbridge Digital',
  brandColorHex = '#075985'
): Promise<void> {
  const { jsPDF } = await import('jspdf');
  const doc = new jsPDF({ unit: 'pt', format: 'a4' });
  const pageWidth = doc.internal.pageSize.getWidth();
  const margin = 44;
  let y = 48;

  // Header band
  doc.setFillColor(brandColorHex);
  doc.rect(0, 0, pageWidth, 86, 'F');

  doc.setTextColor('#FFFFFF');
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(18);
  doc.text(agencyName || 'LeadPulse Agency', margin, 38);

  doc.setFont('helvetica', 'normal');
  doc.setFontSize(10);
  doc.text('White-Label Local SEO & Technical Audit Report', margin, 58);
  doc.text(`Prepared ${new Date().toLocaleDateString()}`, pageWidth - margin, 58, {
    align: 'right',
  });

  y = 118;
  doc.setTextColor('#3F382C');
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(20);
  doc.text(report.businessName, margin, y);

  y += 20;
  doc.setFont('helvetica', 'normal');
  doc.setFontSize(10);
  doc.setTextColor('#6B6354');
  doc.text(
    `${report.location}  |  ${report.phone}  |  Rating: ${report.rating} (${report.reviewsCount} reviews)  |  Priority: ${report.priority}`,
    margin,
    y
  );

  // Score Boxes
  y += 24;
  const boxW = (pageWidth - margin * 2 - 24) / 4;
  const metrics = [
    { label: 'SEO Health Score', value: report.seoHealthScore !== null ? `${report.seoHealthScore}/100` : 'N/A' },
    { label: 'Opportunity Score', value: report.opportunityScore !== null ? `${report.opportunityScore}/100` : 'N/A' },
    { label: 'HTTP & TTFB', value: report.httpTtfb },
    { label: 'Word Count', value: String(report.wordCount) },
  ];

  metrics.forEach((m, idx) => {
    const x = margin + idx * (boxW + 8);
    doc.setFillColor('#F7F1E6');
    doc.setDrawColor('#E5DDD0');
    doc.roundedRect(x, y, boxW, 52, 6, 6, 'FD');
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(8.5);
    doc.setTextColor('#6B6354');
    doc.text(m.label, x + 10, y + 18);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(14);
    doc.setTextColor('#3F382C');
    doc.text(m.value, x + 10, y + 38);
  });

  y += 76;
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(12);
  doc.setTextColor('#3F382C');
  doc.text('Executive Summary & Outreach Opportunity', margin, y);

  y += 16;
  doc.setFont('helvetica', 'normal');
  doc.setFontSize(10);
  doc.setTextColor('#3F382C');
  const summaryLines = doc.splitTextToSize(
    report.executiveSummary || report.icebreakerHook,
    pageWidth - margin * 2
  );
  doc.text(summaryLines, margin, y);
  y += summaryLines.length * 14 + 16;

  // Technical SEO Checks
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(12);
  doc.text('Technical & On-Page SEO Audit (13 Checks)', margin, y);
  y += 16;

  doc.setFontSize(9);
  report.technicalChecks.forEach((check) => {
    if (y > 760) {
      doc.addPage();
      y = 48;
    }
    const statusColor =
      check.status === 'Pass' ? '#065F46' : check.status === 'Warning' ? '#92400E' : '#991B1B';
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(statusColor);
    doc.text(`[${check.status.toUpperCase()}]`, margin, y);

    doc.setTextColor('#3F382C');
    doc.text(check.name, margin + 64, y);
    y += 12;

    doc.setFont('helvetica', 'normal');
    doc.setTextColor('#6B6354');
    const sugLines = doc.splitTextToSize(check.suggestion, pageWidth - margin * 2 - 64);
    doc.text(sugLines, margin + 64, y);
    y += sugLines.length * 11 + 6;
  });

  // Local Signals
  if (y > 680) {
    doc.addPage();
    y = 48;
  } else {
    y += 10;
  }
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(12);
  doc.setTextColor('#3F382C');
  doc.text('Local SEO & Marketing Signals', margin, y);
  y += 16;

  doc.setFontSize(9);
  report.localSignals.forEach((sig) => {
    const statusColor =
      sig.status === 'Pass' ? '#065F46' : sig.status === 'Warning' ? '#92400E' : '#991B1B';
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(statusColor);
    doc.text(`[${sig.status.toUpperCase()}]`, margin, y);
    doc.setFont('helvetica', 'normal');
    doc.setTextColor('#3F382C');
    doc.text(sig.name, margin + 64, y);
    y += 15;
  });

  const slug = report.businessName.toLowerCase().replace(/[^a-z0-9]+/g, '-');
  doc.save(`${slug}-seo-audit-report.pdf`);
}
