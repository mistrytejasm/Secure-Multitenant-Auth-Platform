import { Navigate, Route, Routes } from "react-router-dom";
import { GuestOnly, RequireAuth, RequirePermission } from "./auth/guards";
import { AppLayout } from "./components/layout/AppLayout";
import { ApiKeysPage } from "./pages/app/ApiKeysPage";
import { ChatPage } from "./pages/app/ChatPage";
import { KnowledgeBasePage } from "./pages/app/KnowledgeBasePage";
import { KnowledgeBasesPage } from "./pages/app/KnowledgeBasesPage";
import { SearchPage } from "./pages/app/SearchPage";
import { UsagePage } from "./pages/app/UsagePage";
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
        <Route path="chat" element={<RequirePermission permission="chat:use"><ChatPage /></RequirePermission>} />
        <Route path="knowledge-bases" element={<RequirePermission permission="knowledge_bases:read"><KnowledgeBasesPage /></RequirePermission>} />
        <Route path="knowledge-bases/:kbId" element={<RequirePermission permission="knowledge_bases:read"><KnowledgeBasePage /></RequirePermission>} />
        <Route path="search" element={<RequirePermission permission="chat:use"><SearchPage /></RequirePermission>} />
        <Route path="usage" element={<RequirePermission permission="usage:read"><UsagePage /></RequirePermission>} />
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
