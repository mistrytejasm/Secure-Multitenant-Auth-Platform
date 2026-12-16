export type TenantSummary = { tenant_id: string; name: string; slug: string; role: string };

export type Me = {
  id: string;
  name: string;
  email: string;
  mfa_enabled: boolean;
  created_at: string;
  tenant: { id: string; name: string; slug: string };
  membership_id: string;
  role: string;
  permissions: string[];
  tenants: TenantSummary[];
};

export type LoginResult =
  | { status: "authenticated"; access_token: string; expires_in: number }
  | { status: "mfa_required"; mfa_token: string }
  | { status: "tenant_selection_required"; tenants: { slug: string; name: string; role: string }[] };

export type Role = {
  id: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
  member_count: number;
};

export type Permission = { id: string; code: string; description: string | null };

export type Member = {
  id: string;
  user_id: string;
  name: string;
  email: string;
  role_id: string;
  role_name: string;
  status: "active" | "suspended";
  joined_at: string;
};

export type Invitation = {
  id: string;
  email: string;
  role_id: string;
  role_name: string;
  expires_at: string;
  expired: boolean;
  created_at: string;
};

export type ApiKey = {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  is_active: boolean;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string;
};

export type AuditLog = {
  id: string;
  event_type: string;
  user_id: string | null;
  user_email: string | null;
  ip_address: string | null;
  details: Record<string, unknown>;
  created_at: string;
};

export type Session = {
  id: string;
  tenant_name: string;
  user_agent: string | null;
  ip_address: string | null;
  last_active_at: string;
  expires_at: string;
  current: boolean;
};

export type Tenant = { id: string; name: string; slug: string; is_active: boolean; created_at: string };
