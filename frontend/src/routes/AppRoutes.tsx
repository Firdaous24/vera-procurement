import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { AuditTimelinePage } from "../features/audit/AuditTimelinePage";
import { ApprovalsPage } from "../features/approvals/ApprovalsPage";
import { ProcurementAssistantPage } from "../features/assistant/ProcurementAssistantPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { ManagedActionDetailPage } from "../features/managed-actions/ManagedActionDetailPage";
import { ManagedActionsPage } from "../features/managed-actions/ManagedActionsPage";
import { SLAManagementPage } from "../features/sla/SLAManagementPage";
import { UsersPage } from "../features/users/UsersPage";
import { usePermission } from "../auth/AuthContext";
import { AppLayout } from "../layouts/AppLayout";
import { TenderDetailPage } from "../pages/TenderDetailPage";
import { TendersPage } from "../pages/TendersPage";
import { NotFoundPage } from "../pages/NotFoundPage";

export function AppRoutes() {
  const canUseAssistant = usePermission("assistant.use");
  const canDecide = usePermission("validation.decide");
  const isAdmin = usePermission("admin.access");
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route
          index
          element={
            canUseAssistant ? <ProcurementAssistantPage /> : <Navigate to="/admin/tenders" replace />
          }
        />
        <Route path="/assistant" element={<Navigate to="/" replace />} />
        <Route path="/admin/dashboard" element={<DashboardPage />} />
        <Route path="/admin/tenders" element={<TendersPage />} />
        <Route path="/admin/tenders/:tenderReference" element={<TenderDetailPage />} />
        <Route path="/admin/actions" element={<ManagedActionsPage />} />
        <Route path="/admin/actions/:actionId" element={<ManagedActionDetailPage />} />
        <Route path="/admin/sla" element={<SLAManagementPage />} />
        <Route path="/admin/audit" element={<AuditTimelinePage />} />
        {canDecide ? <Route path="/approvals" element={<ApprovalsPage />} /> : null}
        {isAdmin ? <Route path="/admin/users" element={<UsersPage />} /> : null}
        <Route path="/dashboard" element={<Navigate to="/admin/dashboard" replace />} />
        <Route path="/tenders" element={<Navigate to="/admin/tenders" replace />} />
        <Route path="/tenders/:tenderReference" element={<LegacyTenderRedirect />} />
        <Route path="/actions" element={<Navigate to="/admin/actions" replace />} />
        <Route path="/actions/:actionId" element={<LegacyActionRedirect />} />
        <Route path="/sla" element={<Navigate to="/admin/sla" replace />} />
        <Route path="/audit" element={<Navigate to="/admin/audit" replace />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

function LegacyActionRedirect() {
  const { actionId = "" } = useParams();
  return <Navigate to={`/admin/actions/${encodeURIComponent(actionId)}`} replace />;
}

function LegacyTenderRedirect() {
  const { tenderReference = "" } = useParams();
  return <Navigate to={`/admin/tenders/${encodeURIComponent(tenderReference)}`} replace />;
}
