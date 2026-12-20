import {
  BarChart3,
  Building2,
  Check,
  ChevronsUpDown,
  KeyRound,
  LayoutDashboard,
  Library,
  LogOut,
  Menu,
  MessageSquare,
  ScrollText,
  Search,
  Settings,
  ShieldCheck,
  ShieldHalf,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { errorMessage } from "../../lib/api";
import { Avatar, Badge, Dropdown, OrgMark, useToast } from "../ui";
import { BrandMark } from "./AuthLayout";

type NavItem = { to: string; label: string; icon: LucideIcon; permission?: string };

const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Workspace",
    items: [
      { to: "/app", label: "Overview", icon: LayoutDashboard },
      { to: "/app/chat", label: "Ask", icon: MessageSquare, permission: "chat:use" },
      { to: "/app/knowledge-bases", label: "Knowledge bases", icon: Library, permission: "knowledge_bases:read" },
      { to: "/app/search", label: "Search", icon: Search, permission: "chat:use" },
      { to: "/app/usage", label: "Usage", icon: BarChart3, permission: "usage:read" },
    ],
  },
  {
    section: "Administration",
    items: [
      { to: "/app/members", label: "Members", icon: Users, permission: "memberships:read" },
      { to: "/app/roles", label: "Roles & permissions", icon: ShieldHalf, permission: "roles:read" },
      { to: "/app/api-keys", label: "API keys", icon: KeyRound, permission: "api_keys:create" },
      { to: "/app/audit-logs", label: "Audit log", icon: ScrollText, permission: "audit_logs:read" },
      { to: "/app/settings", label: "Organization", icon: Building2, permission: "settings:read" },
    ],
  },
  { section: "Account", items: [{ to: "/app/security", label: "Security", icon: ShieldCheck }] },
];

export function AppLayout() {
  const { me, can, switchTenant, logout } = useAuth();
  const [navOpen, setNavOpen] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  const location = useLocation();
  if (!me) return null;

  const onSwitch = async (slug: string) => {
    try {
      await switchTenant(slug);
      navigate("/app");
      toast({ kind: "success", title: "Organization switched" });
    } catch (e) {
      toast({ kind: "error", title: "Couldn't switch organization", description: errorMessage(e) });
    }
  };

  return (
    <div className="app-shell">
      <aside className={`sidebar ${navOpen ? "open" : ""}`} onClick={() => setNavOpen(false)}>
        <BrandMark to="/app" />
        <nav>
          {NAV.map((group) => {
            const items = group.items.filter((i) => !i.permission || can(i.permission));
            if (!items.length) return null;
            return (
              <div key={group.section}>
                <div className="nav-section">{group.section}</div>
                {items.map(({ to, label, icon: Icon }) => (
                  <NavLink key={to} to={to} end={to === "/app"} className="nav-link">
                    <Icon size={17} />
                    {label}
                  </NavLink>
                ))}
              </div>
            );
          })}
        </nav>
        <div className="sidebar-foot">
          Signed in to <b style={{ color: "var(--text-2)" }}>{me.tenant.name}</b> as <b style={{ color: "var(--text-2)" }}>{me.role}</b>
        </div>
      </aside>
      <div className={`scrim ${navOpen ? "open" : ""}`} onClick={() => setNavOpen(false)} />

      <div className="main">
        <header className="topbar">
          <button className="btn btn-ghost btn-icon menu-toggle" onClick={() => setNavOpen(true)} aria-label="Open menu">
            <Menu size={18} />
          </button>

          <Dropdown
            align="left"
            trigger={() => (
              <button className="trigger" aria-label="Switch organization">
                <OrgMark name={me.tenant.name} />
                <span style={{ fontWeight: 650, maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {me.tenant.name}
                </span>
                <ChevronsUpDown size={14} className="faint" />
              </button>
            )}
          >
            {(close) => (
              <>
                <div className="menu-label">Your organizations</div>
                {me.tenants.map((t) => (
                  <button
                    key={t.slug}
                    className="menu-item"
                    onClick={() => {
                      close();
                      if (t.slug !== me.tenant.slug) onSwitch(t.slug);
                    }}
                  >
                    <OrgMark name={t.name} size={24} />
                    <span style={{ flex: 1 }}>
                      <div style={{ fontWeight: 600 }}>{t.name}</div>
                      <div className="faint small">{t.role}</div>
                    </span>
                    {t.slug === me.tenant.slug && <Check size={16} color="var(--brand)" />}
                  </button>
                ))}
              </>
            )}
          </Dropdown>

          <div className="spacer" />
          <Badge tone="brand">{me.role}</Badge>

          <Dropdown
            trigger={() => (
              <button className="trigger" aria-label="Account menu">
                <Avatar name={me.name} size={28} />
                <span className="hide-sm" style={{ fontWeight: 600 }}>
                  {me.name.split(" ")[0]}
                </span>
              </button>
            )}
          >
            {(close) => (
              <>
                <div style={{ padding: "8px 10px 10px" }}>
                  <div style={{ fontWeight: 650 }}>{me.name}</div>
                  <div className="faint small">{me.email}</div>
                </div>
                <div className="menu-sep" />
                <button
                  className="menu-item"
                  onClick={() => {
                    close();
                    navigate("/app/security");
                  }}
                >
                  <ShieldCheck size={16} /> Security
                </button>
                {can("settings:read") && (
                  <button
                    className="menu-item"
                    onClick={() => {
                      close();
                      navigate("/app/settings");
                    }}
                  >
                    <Settings size={16} /> Organization settings
                  </button>
                )}
                <div className="menu-sep" />
                <button
                  className="menu-item danger"
                  onClick={async () => {
                    close();
                    await logout();
                    navigate("/login", { replace: true });
                  }}
                >
                  <LogOut size={16} /> Sign out
                </button>
              </>
            )}
          </Dropdown>
        </header>

        <main className="content" key={location.pathname + me.tenant.id}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
