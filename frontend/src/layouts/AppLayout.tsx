import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuthSession } from "../auth/AuthContext";
import { HeaderSlot } from "../design/headerSlot";
import { Icon } from "../design/Icon";
import { Scenery } from "../design/Scenery";
import { useTheme } from "../design/theme";
import { Toast } from "../design/Toast";
import { showMessage } from "../design/toastStore";
import { texts } from "../texts";
import { menuFor } from "./menu";

const t = texts.menu;

export function AppLayout() {
  const { user, signOut } = useAuthSession();
  const { pathname } = useLocation();
  const [theme, toggleTheme] = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const main = useRef<HTMLElement>(null);
  const lastPath = useRef(pathname);
  const { main: entries, more } = menuFor(user.roles);

  useEffect(() => {
    setMenuOpen(false);
    if (lastPath.current === pathname) return;
    lastPath.current = pathname;
    // A new page is read from its start, not from the link that led to it.
    main.current?.focus({ preventScroll: true });
    main.current?.scrollTo?.(0, 0);
  }, [pathname]);

  async function leave() {
    try {
      await signOut();
    } catch {
      showMessage(texts.account.signOutFailed);
    }
  }

  return (
    <HeaderSlot.Provider value={slot}>
      <div className="shell">
        <a className="v skip-link" href="#content">
          {t.skip}
        </a>
        <Scenery stars={pathname === "/" || pathname === "/assistant"} />
        <header className="v top">
          <Link className="logo" to="/" aria-label={t.logo}>
            VERA
          </Link>
          <button
            type="button"
            className="menu-button"
            aria-expanded={menuOpen}
            aria-controls="main-menu"
            onClick={() => setMenuOpen((open) => !open)}
          >
            <Icon name={menuOpen ? "cross" : "menu"} />
            {t.open}
          </button>
          <nav id="main-menu" className={menuOpen ? "menu open" : "menu"} aria-label={t.label}>
            {entries.map((entry) => (
              <NavLink key={entry.path} to={entry.path} end={entry.path === "/"} onClick={() => setMenuOpen(false)}>
                {entry.label}
              </NavLink>
            ))}
            {more.length ? (
              <Popover
                className="more-button"
                here={more.some((entry) => pathname.startsWith(entry.path))}
                label={
                  <>
                    {t.more}
                    <Icon name="down" size={16} />
                  </>
                }
              >
                {more.map((entry) => (
                  <NavLink key={entry.path} to={entry.path} onClick={() => setMenuOpen(false)}>
                    {entry.label}
                  </NavLink>
                ))}
              </Popover>
            ) : null}
          </nav>
          <div ref={setSlot} className="slot" />
          <button
            type="button"
            className="round"
            aria-label={theme === "light" ? t.dark : t.light}
            onClick={toggleTheme}
          >
            <Icon name={theme === "light" ? "moon" : "sun"} />
          </button>
          <Popover
            className="who"
            label={
              <>
                <span className="who-name">
                  <strong>{user.display_name}</strong>
                  <span>{user.role_label}</span>
                </span>
                <span className="initials" aria-hidden="true">
                  {user.initials}
                </span>
                <Icon name="down" size={16} />
              </>
            }
          >
            <p>{user.email}</p>
            <Link to="/account">{texts.account.title}</Link>
            <button type="button" onClick={() => void leave()}>
              {texts.account.signOut}
            </button>
          </Popover>
        </header>
        <main id="content" ref={main} tabIndex={-1}>
          <Outlet />
        </main>
        <Toast />
      </div>
    </HeaderSlot.Provider>
  );
}

/** A screen that still has its former look, inside the new frame. */
export function FormerScreen() {
  return (
    <div className="former">
      <Outlet />
    </div>
  );
}

/** A button that unfolds a short list. Escape, a choice or a click elsewhere closes it. */
function Popover({
  label,
  className,
  here = false,
  children
}: {
  label: ReactNode;
  className: string;
  here?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPress = (event: MouseEvent) => {
      if (event.target instanceof Node && !box.current?.contains(event.target)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("mousedown", onPress);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPress);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div
      className="pop"
      ref={box}
      onBlur={(event) => {
        if (event.relatedTarget && !box.current?.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={button}
        type="button"
        className={here ? `${className} here` : className}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {label}
      </button>
      <div className={open ? "popover open" : "popover"} onClick={() => setOpen(false)}>
        {children}
      </div>
    </div>
  );
}
