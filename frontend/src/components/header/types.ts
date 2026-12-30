/** `post` is the sign-out form token; a link that has it is submitted as a POST form, never followed. */
export type HeaderLink = { href: string; label: string; icon: string; post?: string };
export type HeaderMessages = {
  skip: string; home: string; navigation: string; languages: string; changeLanguage: string;
  menu: string; openMenu: string; closeMenu: string; close: string; userMenu: string;
  theme: string; lightTheme: string; darkTheme: string; adminWarning: string;
  notifications: string; markRead: string; all: string; empty: string; loading: string;
  loadError: string; markError: string;
  /** Text and language of the fundraising link; absent means the Finnish source text. */
  fundraising?: string; fundraisingLang?: string;
};
export type HeaderProps = {
  brand: string; home: string; path: string; role: string; links: HeaderLink[];
  languages: { code: string; name: string; href: string; active: boolean }[];
  fundraising: string | null;
  account: { name: string; picture: string | null; links: HeaderLink[]; globalAdmin: boolean } | null;
  notifications: { list: string; markRead: string; all: string; unread: number };
  messages: HeaderMessages;
};
