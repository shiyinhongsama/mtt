interface IconProps {
  name: "today" | "library" | "add" | "me" | "logo";
  className?: string;
}

/** 轻量线性图标，避免为四个导航入口引入整套图标依赖。 */
export default function Icon({ name, className }: IconProps) {
  const paths = {
    today: <><path d="M7 3v3m10-3v3M4 9h16" /><rect x="4" y="5" width="16" height="16" rx="4" /><path d="m9 15 2 2 4-5" /></>,
    library: <><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5v-13A2.5 2.5 0 0 1 6.5 3Z" /><path d="M9 7h7m-7 4h5" /></>,
    add: <><path d="M12 5v14M5 12h14" /><rect x="3" y="3" width="18" height="18" rx="6" /></>,
    me: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
    logo: <><path d="M5 5.5A2.5 2.5 0 0 1 7.5 3H11v16H7.5A2.5 2.5 0 0 0 5 21.5v-16Zm14 0A2.5 2.5 0 0 0 16.5 3H13v16h3.5a2.5 2.5 0 0 1 2.5 2.5v-16Z" /><path d="m17 7 .6 1.4L19 9l-1.4.6L17 11l-.6-1.4L15 9l1.4-.6L17 7Z" /></>,
  };
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {paths[name]}
    </svg>
  );
}
