const paths = {
  shield: (
    <>
      <path d="M12 22s7-3.5 7-10V5l-7-3-7 3v7c0 6.5 7 10 7 10Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  robot: (
    <>
      <path d="M12 6V3H9m-5 8H2m20 0h-2M4 9a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H9l-5 3v-6Z" />
      <path d="M9 11v2m6-2v2" />
    </>
  ),
  compose: (
    <>
      <path d="M11 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5" />
      <path d="m16 4 2-2 4 4-10 10-4 1 1-4Z" />
    </>
  ),
  history: (
    <>
      <path d="M3 11a9 9 0 1 1 2.5 7M3 4v7h7m2-4v5l4 2" />
    </>
  ),
  collapse: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M15 4v16m-7-12 4 4-4 4" />
    </>
  ),
  sparkle: (
    <>
      <path d="M10 3c.5 5.5 2.5 7.5 8 8-5.5.5-7.5 2.5-8 8-.5-5.5-2.5-7.5-8-8 5.5-.5 7.5-2.5 8-8Zm10-1v6m-3-3h6m-3 11v5m-2.5-2.5h5" />
    </>
  ),
  up: <path d="M12 20V5m-6 6 6-6 6 6" />,
  chevron: <path d="m6 9 6 6 6-6" />,
  refresh: (
    <path d="M20 7v5h-5m5 0a8 8 0 0 0-13.7-5.7M4 17v-5h5m-5 0a8 8 0 0 0 13.7 5.7" />
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M10 3h4l.6 3 2 .9 2.7-1.1 2 3.4-2.2 2v2l2.2 2-2 3.4-2.7-1.1-2 .9-.6 3h-4l-.6-3-2-.9-2.7 1.1-2-3.4 2.2-2v-2l-2.2-2 2-3.4 2.7 1.1 2-.9Z" />
    </>
  ),
  logout: (
    <path d="M11 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5m3-12 4 4-4 4m-4-4h8" />
  ),
  "arrow-right": <path d="M4 12h15m-6-6 6 6-6 6" />,
};

export function Icon({ name }: { readonly name: keyof typeof paths }) {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
