import { Navigate, Route, Routes } from "react-router-dom";
import { GuestOnly, RequireAuth, RequirePermission } from "./auth/guards";
import { AppLayout } from "./components/layout/AppLayout";
import { ApiKeysPage } from "./pages/app/ApiKeysPage";
import { AuditLogsPage } from "./pages/app/AuditLogsPage";
import { MembersPage } from "./pages/app/MembersPage";
import { OverviewPage } from "./pages/app/OverviewPage";
import { RolesPage } from "./pages/app/RolesPage";
import { SecurityPage } from "./pages/app/SecurityPage";
import { SettingsPage } from "./pages/app/SettingsPage";
import { ForgotPasswordPage, ResendVerificationPage, ResetPasswordPage, VerifyEmailPage } from "./pages/public/EmailFlows";
import { LoginPage } from "./pages/public/LoginPage";
import { AcceptInvitePage, LandingPage, NotFoundPage, UnauthorizedPage } from "./pages/public/MiscPages";
import { RegisterPage } from "./pages/public/RegisterPage";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
      <Route path="/register" element={<GuestOnly><RegisterPage /></GuestOnly>} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/resend-verification" element={<ResendVerificationPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/accept-invite" element={<AcceptInvitePage />} />

      <Route path="/app" element={<RequireAuth><AppLayout /></RequireAuth>}>
        <Route index element={<OverviewPage />} />
        <Route path="members" element={<RequirePermission permission="memberships:read"><MembersPage /></RequirePermission>} />
        <Route path="roles" element={<RequirePermission permission="roles:read"><RolesPage /></RequirePermission>} />
        <Route path="api-keys" element={<RequirePermission permission="api_keys:create"><ApiKeysPage /></RequirePermission>} />
        <Route path="audit-logs" element={<RequirePermission permission="audit_logs:read"><AuditLogsPage /></RequirePermission>} />
        <Route path="settings" element={<RequirePermission permission="settings:read"><SettingsPage /></RequirePermission>} />
        <Route path="security" element={<SecurityPage />} />
        <Route path="unauthorized" element={<UnauthorizedPage />} />
        <Route path="*" element={<Navigate to="/app" replace />} />
      </Route>

      <Route path="/dashboard" element={<Navigate to="/app" replace />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
