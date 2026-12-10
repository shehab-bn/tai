// Small line icons (1.6px stroke) so the UI needs no icon package.
type P = { size?: number };
const svg = (d: React.ReactNode, size = 18) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    {d}
  </svg>
);

export const IconPlus = ({ size }: P) => svg(<path d="M12 5v14M5 12h14" />, size);
export const IconArrowUp = ({ size }: P) => svg(<path d="M12 19V5M6 11l6-6 6 6" />, size);
export const IconSidebar = ({ size }: P) => svg(<><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" /></>, size);
export const IconShield = ({ size }: P) => svg(<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6l7-3z" />, size);
export const IconServer = ({ size }: P) => svg(<><rect x="4" y="4" width="16" height="7" rx="2" /><rect x="4" y="13" width="16" height="7" rx="2" /><path d="M8 7.5h.01M8 16.5h.01" /></>, size);
export const IconList = ({ size }: P) => svg(<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" />, size);
export const IconChevron = ({ size }: P) => svg(<path d="M9 6l6 6-6 6" />, size);
export const IconTerminal = ({ size }: P) => svg(<><path d="M5 8l4 4-4 4" /><path d="M12 16h7" /></>, size);
export const IconChat = ({ size }: P) => svg(<path d="M5 18l-1 3 4-2h8a4 4 0 004-4V8a4 4 0 00-4-4H8a4 4 0 00-4 4v7" />, size);

// TosAI mark: a server stack with a spark — our own, not anyone else's logo.
export function Mark({ size = 28 }: P) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect x="5" y="7" width="22" height="7" rx="2.5" fill="var(--accent)" />
      <rect x="5" y="18" width="22" height="7" rx="2.5" fill="var(--accent)" opacity="0.55" />
      <circle cx="10" cy="10.5" r="1.4" fill="#fff" />
      <circle cx="10" cy="21.5" r="1.4" fill="#fff" />
    </svg>
  );
}
