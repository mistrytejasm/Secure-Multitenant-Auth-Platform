import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useAuth } from "../../auth/AuthContext";
import { Alert, Button, Card, Field, SkeletonRows, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { dateTime } from "../../lib/format";
import type { Tenant } from "../../lib/types";

export function SettingsPage() {
  const { can, me, reloadMe } = useAuth();
  const toast = useToast();
  const tenant = useQuery({ queryKey: ["tenant"], queryFn: async () => (await api.get<Tenant>("/tenants/current")).data });
  const [orgDraft, setOrgDraft] = useState<string | null>(null);
  const orgName = orgDraft ?? tenant.data?.name ?? "";
  const [name, setName] = useState(me?.name ?? "");
  const [orgError, setOrgError] = useState("");
  const [profileError, setProfileError] = useState("");

  const saveOrg = useMutation({
    mutationFn: () => api.patch("/tenants/current", { name: orgName }),
    onSuccess: async () => {
      await Promise.all([tenant.refetch(), reloadMe()]);
      setOrgDraft(null);
      toast({ kind: "success", title: "Organization updated" });
    },
    onError: (e) => setOrgError(errorMessage(e)),
  });
  const saveProfile = useMutation({
    mutationFn: () => api.patch("/users/me", { name }),
    onSuccess: async () => {
      await reloadMe();
      toast({ kind: "success", title: "Profile updated" });
    },
    onError: (e) => setProfileError(errorMessage(e)),
  });
  const canEdit = can("settings:update");

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Settings</h1>
          <p>Organization details and your personal profile.</p>
        </div>
      </div>
      <div className="stack">
        <Card
          title="Organization"
          description={canEdit ? "Visible to every member." : "Only members with settings:update can change this."}
          footer={
            canEdit && (
              <Button
                onClick={() => {
                  setOrgError("");
                  saveOrg.mutate();
                }}
                loading={saveOrg.isPending}
                disabled={orgName.trim().length < 2 || orgName === tenant.data?.name}
              >
                Save changes
              </Button>
            )
          }
        >
          {tenant.isLoading ? (
            <SkeletonRows rows={2} cols={2} />
          ) : tenant.isError ? (
            <Alert>{errorMessage(tenant.error)}</Alert>
          ) : (
            <div className="form-stack" style={{ maxWidth: 520 }}>
              {orgError && <Alert>{orgError}</Alert>}
              <Field label="Organization name" value={orgName} onChange={(e) => setOrgDraft(e.target.value)} disabled={!canEdit} />
              <dl className="kv">
                <dt>Slug</dt>
                <dd className="mono">{tenant.data!.slug}</dd>
                <dt>Organization ID</dt>
                <dd className="mono small">{tenant.data!.id}</dd>
                <dt>Created</dt>
                <dd>{dateTime(tenant.data!.created_at)}</dd>
              </dl>
            </div>
          )}
        </Card>

        <Card
          title="Your profile"
          description="Your name is shown to members of every organization you belong to."
          footer={
            <Button
              onClick={() => {
                setProfileError("");
                saveProfile.mutate();
              }}
              loading={saveProfile.isPending}
              disabled={name.trim().length < 2 || name === me?.name}
            >
              Save profile
            </Button>
          }
        >
          <div className="form-stack" style={{ maxWidth: 520 }}>
            {profileError && <Alert>{profileError}</Alert>}
            <Field label="Full name" value={name} onChange={(e) => setName(e.target.value)} />
            <Field label="Email" value={me?.email ?? ""} disabled hint="Email changes aren't supported yet." />
          </div>
        </Card>
      </div>
    </>
  );
}
