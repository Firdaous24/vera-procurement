import { Navigate, Route, Routes, useParams, useSearchParams } from "react-router-dom";
import { AuditTimelinePage } from "../features/audit/AuditTimelinePage";
import { ApprovalsPage } from "../features/approvals/ApprovalsPage";
import { ProcurementAssistantPage } from "../features/assistant/ProcurementAssistantPage";
import { ConnectionsPage } from "../features/connections/ConnectionsPage";
import { HomePage } from "../features/home/HomePage";
import { ManagedActionDetailPage } from "../features/managed-actions/ManagedActionDetailPage";
import { ManagedActionsPage } from "../features/managed-actions/ManagedActionsPage";
import { RegistryPage } from "../features/registry/RegistryPage";
import { SLAManagementPage } from "../features/sla/SLAManagementPage";
import { UsersPage } from "../features/users/UsersPage";
import { usePermission } from "../auth/AuthContext";
import { AppLayout, FormerScreen } from "../layouts/AppLayout";
import { AccountPage } from "../pages/AccountPage";
import { TenderDetailPage } from "../pages/TenderDetailPage";
import { NotFoundPage } from "../pages/NotFoundPage";

export function AppRoutes() {
  const canUseAssistant = usePermission("assistant.use");
  const canDecide = usePermission("validation.decide");
  const isAdmin = usePermission("admin.access");
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/account" element={<AccountPage />} />
        {isAdmin ? <Route path="/admin/connections" element={<ConnectionsPage />} /> : null}
        <Route path="*" element={<NotFoundPage />} />
        <Route element={<FormerScreen />}>
        <Route index element={<HomePage />} />
        <Route path="/assistant" element={canUseAssistant ? <OpenedInterview /> : <Navigate to="/" replace />} />
        <Route path="/admin/tenders" element={<RegistryPage />} />
        <Route path="/admin/tenders/:tenderReference" element={<TenderDetailPage />} />
        <Route path="/admin/actions" element={<ManagedActionsPage />} />
        <Route path="/admin/actions/:actionId" element={<ManagedActionDetailPage />} />
        <Route path="/admin/sla" element={<SLAManagementPage />} />
        <Route path="/admin/audit" element={<AuditTimelinePage />} />
        {canDecide ? <Route path="/approvals" element={<ApprovalsPage />} /> : null}
        {isAdmin ? <Route path="/admin/users" element={<UsersPage />} /> : null}
        </Route>
        <Route path="/dashboard" element={<Navigate to="/" replace />} />
        <Route path="/admin/dashboard" element={<Navigate to="/" replace />} />
        <Route path="/tenders" element={<Navigate to="/admin/tenders" replace />} />
        <Route path="/tenders/:tenderReference" element={<LegacyTenderRedirect />} />
        <Route path="/actions" element={<Navigate to="/admin/actions" replace />} />
        <Route path="/actions/:actionId" element={<LegacyActionRedirect />} />
        <Route path="/sla" element={<Navigate to="/admin/sla" replace />} />
        <Route path="/audit" element={<Navigate to="/admin/audit" replace />} />
      </Route>
    </Routes>
  );
}

/** The assistant, on the interview named in the address if there is one. */
function OpenedInterview() {
  const [address] = useSearchParams();
  const sessionId = address.get("dossier");
  return <ProcurementAssistantPage key={sessionId} openSessionId={sessionId} />;
}

function LegacyActionRedirect() {
  const { actionId = "" } = useParams();
  return <Navigate to={`/admin/actions/${encodeURIComponent(actionId)}`} replace />;
}

function LegacyTenderRedirect() {
  const { tenderReference = "" } = useParams();
  return <Navigate to={`/admin/tenders/${encodeURIComponent(tenderReference)}`} replace />;
}
