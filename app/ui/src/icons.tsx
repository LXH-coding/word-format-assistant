type IconProps = {
  className?: string;
};

function iconBase(className?: string) {
  return {
    className: className ?? 'h-4 w-4',
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.8,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true,
  };
}

export function IconWand({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m15 4 5 5" />
      <path d="M4 20 17.5 6.5" />
      <path d="M6 4v3M4.5 5.5h3M18 15v3M16.5 16.5h3" />
    </svg>
  );
}

export function IconSearch({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4 4" />
    </svg>
  );
}

export function IconRefresh({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M20 7v5h-5" />
      <path d="M4 17v-5h5" />
      <path d="M6.1 9A7 7 0 0 1 18.7 7.6L20 12" />
      <path d="M17.9 15A7 7 0 0 1 5.3 16.4L4 12" />
    </svg>
  );
}

export function IconPin({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M9 4h6l-1 6 3 2v2H7v-2l3-2-1-6Z" />
      <path d="M12 14v6" />
    </svg>
  );
}

export function IconExpand({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M9 4H4v5M15 4h5v5M9 20H4v-5M20 15v5h-5" />
    </svg>
  );
}

export function IconCollapse({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5" />
    </svg>
  );
}

export function IconSettings({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <circle cx="12" cy="12" r="2.8" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1a1.7 1.7 0 0 0 1.9.3A1.7 1.7 0 0 0 10 3V2.8h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z" />
    </svg>
  );
}

export function IconImport({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M12 3v11" />
      <path d="m8 10 4 4 4-4" />
      <path d="M5 17v3h14v-3" />
    </svg>
  );
}

export function IconArrowLeft({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m14.5 6-6 6 6 6" />
    </svg>
  );
}

export function IconChevronRight({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

export function IconCheck({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m5 12.5 4.5 4.5L19 7" />
    </svg>
  );
}

export function IconCheckCircle({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <circle cx="12" cy="12" r="8.5" />
      <path d="m8.2 12.2 2.6 2.6 5-5.2" />
    </svg>
  );
}

export function IconAlertTriangle({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M12 4 21 19H3L12 4Z" />
      <path d="M12 9v5M12 17h.01" />
    </svg>
  );
}

export function IconShield({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M12 3 19 6v5c0 4.5-2.8 7.7-7 10-4.2-2.3-7-5.5-7-10V6l7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

export function IconCopy({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <rect x="8" y="8" width="11" height="11" rx="2" />
      <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
    </svg>
  );
}

export function IconX({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m6 6 12 12M18 6 6 18" />
    </svg>
  );
}

export function IconFileText({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="M6 3h8l4 4v14H6V3Z" />
      <path d="M14 3v4h4M9 12h6M9 16h6" />
    </svg>
  );
}

export function IconTable({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <rect x="4" y="5" width="16" height="14" rx="2" />
      <path d="M4 10h16M10 5v14" />
    </svg>
  );
}

export function IconLayers({ className }: IconProps) {
  return (
    <svg {...iconBase(className)}>
      <path d="m12 4 8 4-8 4-8-4 8-4Z" />
      <path d="m4 12 8 4 8-4M4 16l8 4 8-4" />
    </svg>
  );
}

export function Spinner({ className }: IconProps) {
  return (
    <span
      className={`inline-block shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent ${
        className ?? 'h-3.5 w-3.5'
      }`}
      aria-hidden="true"
    />
  );
}
