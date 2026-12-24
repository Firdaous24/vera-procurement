import {
  BarChart3,
  Bell,
  Bot,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  Clock3,
  FileSearch,
  LayoutDashboard,
  Map,
  Menu,
  Moon,
  Palette,
  Settings,
  Search,
  ShieldCheck,
  Sparkles,
  UserRound,
  Users,
  LogOut,
  Sun,
  X
} from "lucide-react";
import type { ReactNode, RefObject } from "react";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth, useAuthSession } from "../auth/AuthContext";
import { ChangePasswordForm } from "../auth/ChangePasswordForm";

type NavigationItem = {
  label: string;
  path: string;
  icon: typeof Bot;
  end?: boolean;
};

const assistantItem: NavigationItem = { label: "Assistant", path: "/", icon: Bot, end: true };

const workspaceTools: Array<{ label: string; icon: typeof Bot; targetId: string }> = [
  { label: "Process Map", icon: Map, targetId: "procurement-brief-progress" },
  { label: "Project Overview", icon: BarChart3, targetId: "assistant-conversation" }
];

const administrationItems: NavigationItem[] = [
  { label: "Admin Dashboard", path: "/admin/dashboard", icon: LayoutDashboard },
  { label: "Tender Registry", path: "/admin/tenders", icon: FileSearch },
  { label: "Managed Actions", path: "/admin/actions", icon: ClipboardList },
  { label: "SLA Management", path: "/admin/sla", icon: Clock3 },
  { label: "Audit & Timeline", path: "/admin/audit", icon: BarChart3 }
];

const approvalsItem: NavigationItem = { label: "À valider", path: "/approvals", icon: ShieldCheck };

const usersItem: NavigationItem = { label: "Users", path: "/admin/users", icon: Users };

type ThemeMode = "light" | "dark";
type AccountPanel = "profile" | "settings" | "preferences" | "password-changed" | "sign-out-failed" | null;

const themeStorageKey = "eva.theme";
const notifications: Array<{ id: string; title: string; body: string; unread: boolean }> = [];

export function AppLayout() {
  const { user: currentUser, signOut } = useAuthSession();
  const canUseAssistant = currentUser.permissions.includes("assistant.use");
  const navigationItems = [
    ...(currentUser.permissions.includes("validation.decide") ? [approvalsItem] : []),
    ...administrationItems,
    ...(currentUser.permissions.includes("admin.access") ? [usersItem] : [])
  ];
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(() => getInitialTheme());
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [accountPanel, setAccountPanel] = useState<AccountPanel>(null);
  const notificationRef = useRef<HTMLDivElement>(null);
  const accountRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const unreadNotifications = notifications.filter((notification) => notification.unread).length;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(themeStorageKey, theme);
    } catch {
      // Theme persistence is best-effort.
    }
  }, [theme]);

  useEffect(() => {
    setNotificationsOpen(false);
    setAccountOpen(false);
  }, [location.pathname]);

  useEscapeToClose(() => {
    setNotificationsOpen(false);
    setAccountOpen(false);
    setAccountPanel(null);
  });
  useOutsideClick(notificationRef, () => setNotificationsOpen(false));
  useOutsideClick(accountRef, () => setAccountOpen(false));

  function focusAssistantRegion(targetId: string) {
    setOpen(false);
    const focusTarget = () => {
      const target = document.getElementById(targetId);
      if (target && "scrollIntoView" in target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      target?.focus({ preventScroll: true });
    };
    if (!document.getElementById(targetId)) {
      navigate("/");
      window.setTimeout(focusTarget, 0);
      return;
    }
    focusTarget();
  }

  function toggleTheme() {
    setTheme((value) => (value === "light" ? "dark" : "light"));
  }

  function openAccountPanel(panel: Exclude<AccountPanel, null>) {
    setAccountOpen(false);
    setAccountPanel(panel);
  }

  async function handleSignOut() {
    setAccountOpen(false);
    try {
      await signOut();
    } catch {
      setAccountPanel("sign-out-failed");
    }
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <span className="brand-mark">EVA</span>
          <span className="brand-copy">
            <strong>Procurement</strong>
            <span>Workspace</span>
          </span>
        </div>
        <nav>
          {canUseAssistant ? (
            <>
              <NavLink to={assistantItem.path} end={assistantItem.end} onClick={() => setOpen(false)}>
                <Bot size={18} aria-hidden="true" />
                <span>{assistantItem.label}</span>
              </NavLink>

              <section className="nav-group" aria-label="Workspace">
                <span>Workspace</span>
                {workspaceTools.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.label}
                      type="button"
                      className="sidebar-tool"
                      onClick={() => focusAssistantRegion(item.targetId)}
                    >
                      <Icon size={20} aria-hidden="true" />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </section>
            </>
          ) : null}

          <section className="nav-group" aria-label="Administration">
            <span>Administration</span>
            {navigationItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink key={item.path} to={item.path} end={item.end} onClick={() => setOpen(false)}>
                  <Icon size={18} aria-hidden="true" />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </section>
        </nav>
        <section className="sidebar-help-card" aria-label="Assistant help">
          <span className="help-illustration" aria-hidden="true">
            <Sparkles size={26} />
          </span>
          <strong>Need help?</strong>
          <p>EVA is here to guide you every step of the way.</p>
          <button type="button">
            How it works
            <ChevronRight size={15} aria-hidden="true" />
          </button>
        </section>
      </aside>
      <div className="app-main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-button"
              aria-label={open ? "Close navigation" : "Open navigation"}
              onClick={() => setOpen((value) => !value)}
            >
              {open ? <X size={20} /> : <Menu size={20} />}
            </button>
            <span className="topbar-app-icon" aria-hidden="true">
              <Sparkles size={20} />
            </span>
            <div className="topbar-title">
              <strong>Welcome back, {currentUser.display_name} 👋</strong>
              <span>Your intelligent procurement guide</span>
            </div>
          </div>
          <div className="topbar-actions" aria-label="Account controls">
            <label className="topbar-search">
              <Search size={16} aria-hidden="true" />
              <span className="sr-only">Search</span>
              <input type="search" placeholder="Search anything..." />
            </label>
            <div className="topbar-popover-wrap" ref={notificationRef}>
              <button
                type="button"
                className="topbar-icon-button"
                aria-label="Notifications"
                aria-haspopup="dialog"
                aria-expanded={notificationsOpen}
                aria-controls="notification-popover"
                onClick={() => {
                  setNotificationsOpen((value) => !value);
                  setAccountOpen(false);
                }}
              >
                <Bell size={18} />
                {unreadNotifications > 0 ? <span className="notification-badge">{unreadNotifications}</span> : null}
              </button>
              {notificationsOpen ? (
                <NotificationPopover unreadCount={unreadNotifications} />
              ) : null}
            </div>
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
            <div className="topbar-popover-wrap" ref={accountRef}>
              <button
                type="button"
                className={`account-menu ${accountOpen ? "open" : ""}`}
                aria-label="Open account menu"
                aria-haspopup="menu"
                aria-expanded={accountOpen}
                aria-controls="account-menu-popover"
                onClick={() => {
                  setAccountOpen((value) => !value);
                  setNotificationsOpen(false);
                }}
              >
                <span className="user-avatar" aria-hidden="true">
                  {currentUser.initials}
                </span>
                <span className="user-info">
                  <strong>{currentUser.display_name}</strong>
                  <span>{currentUser.role_label}</span>
                </span>
                <ChevronDown size={16} aria-hidden="true" className="account-chevron" />
              </button>
              {accountOpen ? (
                <AccountMenu
                  onOpenProfile={() => openAccountPanel("profile")}
                  onOpenSettings={() => openAccountPanel("settings")}
                  onOpenPreferences={() => openAccountPanel("preferences")}
                  onSignOut={() => void handleSignOut()}
                />
              ) : null}
            </div>
          </div>
        </header>
        <main>
          <Outlet />
        </main>
      </div>
      {accountPanel ? (
        <AccountPanelModal
          panel={accountPanel}
          onClose={() => setAccountPanel(null)}
          onPasswordChanged={() => setAccountPanel("password-changed")}
        />
      ) : null}
    </div>
  );
}

function ThemeToggle({ theme, onToggle }: { theme: ThemeMode; onToggle: () => void }) {
  const nextTheme = theme === "light" ? "dark" : "light";
  return (
    <button
      type="button"
      className="topbar-icon-button"
      aria-label={`Switch to ${nextTheme} mode`}
      onClick={onToggle}
    >
      {theme === "light" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
}

function NotificationPopover({ unreadCount }: { unreadCount: number }) {
  return (
    <section id="notification-popover" className="header-popover notification-popover" role="dialog" aria-label="Notifications">
      <header>
        <h2>Notifications</h2>
        {unreadCount > 0 ? <span>{unreadCount} unread</span> : null}
      </header>
      {notifications.length === 0 ? (
        <div className="notification-empty">
          <ShieldCheck size={28} aria-hidden="true" />
          <strong>You're all caught up</strong>
          <span>No new notifications.</span>
        </div>
      ) : (
        <ul>
          {notifications.map((notification) => (
            <li key={notification.id} className={notification.unread ? "unread" : ""}>
              <strong>{notification.title}</strong>
              <span>{notification.body}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function AccountMenu({
  onOpenProfile,
  onOpenSettings,
  onOpenPreferences,
  onSignOut
}: {
  onOpenProfile: () => void;
  onOpenSettings: () => void;
  onOpenPreferences: () => void;
  onSignOut: () => void;
}) {
  const currentUser = useAuth();
  return (
    <section id="account-menu-popover" className="header-popover account-popover" role="menu" aria-label="Account menu">
      <header>
        <span className="user-avatar" aria-hidden="true">
          {currentUser.initials}
        </span>
        <div>
          <h2>{currentUser.display_name}</h2>
          <span>{currentUser.role_label}</span>
        </div>
      </header>
      <MenuButton icon={<UserRound size={17} />} label="My profile" onClick={onOpenProfile} />
      <MenuButton icon={<Settings size={17} />} label="Account settings" onClick={onOpenSettings} />
      <MenuButton icon={<Palette size={17} />} label="Preferences" onClick={onOpenPreferences} />
      <MenuButton icon={<LogOut size={17} />} label="Sign out" onClick={onSignOut} danger />
    </section>
  );
}

function MenuButton({
  icon,
  label,
  onClick,
  danger = false
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button type="button" role="menuitem" className={danger ? "danger" : ""} onClick={onClick}>
      {icon}
      {label}
    </button>
  );
}

function AccountPanelModal({
  panel,
  onClose,
  onPasswordChanged
}: {
  panel: Exclude<AccountPanel, null>;
  onClose: () => void;
  onPasswordChanged: () => void;
}) {
  const { user: currentUser, onSessionChanged } = useAuthSession();
  const titleByPanel = {
    profile: "My profile",
    settings: "Account settings",
    preferences: "Preferences",
    "password-changed": "Password changed",
    "sign-out-failed": "Unable to sign out"
  };
  const bodyByPanel = {
    profile: `${currentUser.email ?? ""}. Ask an administrator to change your name or roles.`,
    settings: "Changing your password signs out your other sessions.",
    preferences: "User preferences are managed locally in this workspace.",
    "password-changed": "Your new password is active. Your other sessions were signed out.",
    "sign-out-failed": "The server could not be reached, so you are still signed in. Try again."
  };

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="account-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="account-modal-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <h2 id="account-modal-title">{titleByPanel[panel]}</h2>
          <button type="button" aria-label="Close account dialog" onClick={onClose}>
            <X size={18} />
          </button>
        </header>
        <div className="account-modal-user">
          <span className="user-avatar" aria-hidden="true">
            {currentUser.initials}
          </span>
          <p>
            <strong>{currentUser.display_name}</strong>
            <span>{currentUser.role_label}</span>
          </p>
        </div>
        <p>{bodyByPanel[panel]}</p>
        {panel === "settings" ? (
          <ChangePasswordForm
            onChanged={(session) => {
              onSessionChanged(session);
              onPasswordChanged();
            }}
          />
        ) : null}
      </section>
    </div>
  );
}

function getInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem(themeStorageKey);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore unavailable storage.
  }
  if (window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

function useEscapeToClose(onClose: () => void) {
  useEffect(() => {
    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);
}

function useOutsideClick(ref: RefObject<HTMLElement>, onOutsideClick: () => void) {
  useEffect(() => {
    function handlePointerDown(event: MouseEvent) {
      const target = event.target;
      if (target instanceof Node && ref.current && !ref.current.contains(target)) {
        onOutsideClick();
      }
    }
    document.addEventListener("mousedown", handlePointerDown);
    return () => document.removeEventListener("mousedown", handlePointerDown);
  }, [onOutsideClick, ref]);
}
