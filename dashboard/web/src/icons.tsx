import type { ComponentChildren } from "preact";

const Icon = ({ children, size = 22 }: { children: ComponentChildren; size?: number }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    class="icon"
  >
    {children}
  </svg>
);

/** The places' marks, drawn for this page: things of a railway where one fits. */
export const ICONS: Record<string, ComponentChildren> = {
  passkey: (
    <Icon>
      <circle cx="9" cy="8" r="4" />
      <path d="M2.5 20c0-4 3-6 6.5-6 1.3 0 2.5.3 3.5.8" />
      <circle cx="17.5" cy="13" r="2.8" />
      <path d="M17.5 15.8V21l1.6-1.3M17.5 18l1.6-1" />
    </Icon>
  ),
  copy: (
    <Icon>
      <rect x="8" y="8" width="12" height="12" rx="2.5" />
      <path d="M16 5.5A2 2 0 0 0 14 4H6a2 2 0 0 0-2 2v8a2 2 0 0 0 1.5 2" />
    </Icon>
  ),
  plus: (
    <Icon>
      <path d="M12 5v14M5 12h14" />
    </Icon>
  ),
  "/": (
    <Icon>
      <path d="M4 20h16M6 20V10l6-5 6 5v10M10 20v-5h4v5" />
    </Icon>
  ),
  "/apps": (
    <Icon>
      <rect x="6.5" y="2.5" width="11" height="19" rx="3" />
      <path d="M10.5 5h3M9.75 13l2.25 2.25L14.25 13M12 15V9.5" />
    </Icon>
  ),
  "/pulls": (
    <Icon>
      <circle cx="6.5" cy="5.5" r="2.25" />
      <circle cx="6.5" cy="18.5" r="2.25" />
      <circle cx="17.5" cy="18.5" r="2.25" />
      <path d="M6.5 7.75v8.5M17.5 16.25V9.5a4 4 0 0 0-4-4H11M13.5 3 11 5.5 13.5 8" />
    </Icon>
  ),
  "/runs": (
    <Icon>
      <path d="M4 6h9M4 12h16M4 18h12" />
      <circle cx="17" cy="6" r="1.75" />
      <circle cx="19.5" cy="18" r="1.75" />
    </Icon>
  ),
  "/tests": (
    <Icon>
      <path d="M4 7.5 6 9.5 9.5 5M4 16.5l2 2 3.5-4.5M13.5 7.5H20M13.5 16.5H20" />
    </Icon>
  ),
  "/metrics": (
    <Icon>
      <path d="M4 20h16M7 16v-4M12 16V5M17 16V9" />
    </Icon>
  ),
  "/repos": (
    <Icon>
      <path d="m12 4 8 4-8 4-8-4 8-4ZM4 12l8 4 8-4M4 16l8 4 8-4" />
    </Icon>
  ),
  "/machines": (
    <Icon>
      <path d="M4 15V8.5A1.5 1.5 0 0 1 5.5 7H9l1.5-2.5h8A1.5 1.5 0 0 1 20 6v9M4 15h16v2H4v-2ZM13 9h4" />
      <circle cx="8" cy="19" r="1.5" />
      <circle cx="16" cy="19" r="1.5" />
    </Icon>
  ),
  "/standards": (
    <Icon>
      <path d="M9 20V4M6 20h6M9 5.5l10-1.5v4L9 9.5" />
    </Icon>
  ),
  "/settings": (
    <Icon>
      <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
      <circle cx="15" cy="7" r="2" />
      <circle cx="9" cy="17" r="2" />
    </Icon>
  ),
  more: (
    <Icon>
      <circle cx="5.5" cy="12" r="1.1" fill="currentColor" />
      <circle cx="12" cy="12" r="1.1" fill="currentColor" />
      <circle cx="18.5" cy="12" r="1.1" fill="currentColor" />
    </Icon>
  ),
  before: (
    <Icon>
      <path d="m14.5 6-6 6 6 6" />
    </Icon>
  ),
  after: (
    <Icon>
      <path d="m9.5 6 6 6-6 6" />
    </Icon>
  ),
  up: (
    <Icon>
      <path d="m6 14.5 6-6 6 6" />
    </Icon>
  ),
  down: (
    <Icon>
      <path d="m6 9.5 6 6 6-6" />
    </Icon>
  ),
  again: (
    <Icon>
      <path d="M19 12a7 7 0 1 1-2.2-5.1M19.2 4v4h-4" />
    </Icon>
  ),
  close: (
    <Icon>
      <path d="m7 7 10 10M17 7 7 17" />
    </Icon>
  ),
  back: (
    <Icon size={26}>
      <path d="M9 6h10.5v12H9l-5.5-6L9 6ZM12 10l4 4M16 10l-4 4" />
    </Icon>
  ),
};
