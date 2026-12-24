import { Navigate, Route, Routes, useParams } from 'react-router-dom';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { canRead, canWrite, firstReadablePath } from './auth/access';
import Layout from './components/Layout';
import AssetDetail from './pages/AssetDetail';
import AssetForm from './pages/AssetForm';
import AuditLog from './pages/AuditLog';
import AiSpend from './pages/AiSpend';
import Approvals from './pages/Approvals';
import Tickets from './pages/Tickets';
import InvoiceImports from './pages/InvoiceImports';
import InvoiceReview from './pages/InvoiceReview';
import TicketDetail from './pages/TicketDetail';
import ApprovalDetail from './pages/ApprovalDetail';
import Assets from './pages/Assets';
import Assignments from './pages/Assignments';
import AgentDeviceDetail from './pages/AgentDeviceDetail';
import AgentTracking from './pages/AgentTracking';
import Dashboard from './pages/Dashboard';
import EmployeeDetail from './pages/EmployeeDetail';
import Employees from './pages/Employees';
import Login from './pages/Login';
import Repairs from './pages/Repairs';
import Reports from './pages/Reports';
import Returns from './pages/Returns';
import Settings from './pages/Settings';
import Software from './pages/Software';
import SoftwareDetail from './pages/SoftwareDetail';
import SoftwareForm from './pages/SoftwareForm';
import VendorDetail from './pages/VendorDetail';
import Vendors from './pages/Vendors';
import { isAdmin } from './auth/access';
import type { ModuleKey } from './types';

function Protected({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="boot">Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

function ModuleRoute({
  module,
  write,
  children,
}: {
  module: ModuleKey;
  write?: boolean;
  children: React.ReactNode;
}) {
  const { user } = useAuth();
  const allowed = write ? canWrite(user, module) : canRead(user, module);
  if (!allowed) return <Navigate to={firstReadablePath(user)} replace />;
  return children;
}

function LegacyInvoiceRedirect() {
  const { id } = useParams();
  return <Navigate to={`/assets/invoices/${id ?? ''}`} replace />;
}

function HomeRoute() {
  const { user } = useAuth();
  if (!canRead(user, 'dashboard')) return <Navigate to={firstReadablePath(user)} replace />;
  return <Dashboard />;
}

function AdminRoute({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  if (!isAdmin(user)) return <Navigate to={firstReadablePath(user)} replace />;
  return children;
}

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/"
          element={
            <Protected>
              <Layout />
            </Protected>
          }
        >
          <Route index element={<HomeRoute />} />
          <Route
            path="employees"
            element={
              <ModuleRoute module="employees">
                <Employees />
              </ModuleRoute>
            }
          />
          <Route
            path="employees/:id"
            element={
              <ModuleRoute module="employees">
                <EmployeeDetail />
              </ModuleRoute>
            }
          />
          <Route
            path="vendors"
            element={
              <ModuleRoute module="vendors">
                <Vendors />
              </ModuleRoute>
            }
          />
          <Route
            path="vendors/:id"
            element={
              <ModuleRoute module="vendors">
                <VendorDetail />
              </ModuleRoute>
            }
          />
          <Route
            path="assets"
            element={
              <ModuleRoute module="assets">
                <Assets />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/servers"
            element={
              <ModuleRoute module="assets">
                <Assets />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/new"
            element={
              <ModuleRoute module="assets" write>
                <AssetForm />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/invoices"
            element={
              <ModuleRoute module="invoices">
                <InvoiceImports />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/invoices/:id"
            element={
              <ModuleRoute module="invoices">
                <InvoiceReview />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/:id/edit"
            element={
              <ModuleRoute module="assets" write>
                <AssetForm />
              </ModuleRoute>
            }
          />
          <Route
            path="assets/:id"
            element={
              <ModuleRoute module="assets">
                <AssetDetail />
              </ModuleRoute>
            }
          />
          <Route
            path="software"
            element={
              <ModuleRoute module="software">
                <Software />
              </ModuleRoute>
            }
          />
          <Route
            path="software/ai-spend"
            element={
              <ModuleRoute module="ai_spend">
                <AiSpend />
              </ModuleRoute>
            }
          />
          <Route
            path="software/new"
            element={
              <ModuleRoute module="software" write>
                <SoftwareForm />
              </ModuleRoute>
            }
          />
          <Route
            path="software/:id/edit"
            element={
              <ModuleRoute module="software" write>
                <SoftwareForm />
              </ModuleRoute>
            }
          />
          <Route
            path="software/:id"
            element={
              <ModuleRoute module="software">
                <SoftwareDetail />
              </ModuleRoute>
            }
          />
          <Route
            path="assignments"
            element={
              <ModuleRoute module="assignments">
                <Assignments />
              </ModuleRoute>
            }
          />
          <Route
            path="repairs"
            element={
              <ModuleRoute module="repairs">
                <Repairs />
              </ModuleRoute>
            }
          />
          <Route
            path="returns"
            element={
              <ModuleRoute module="returns">
                <Returns />
              </ModuleRoute>
            }
          />
          <Route
            path="reports"
            element={
              <ModuleRoute module="reports">
                <Reports />
              </ModuleRoute>
            }
          />
          {/* AI spend moved into Software; the old address still works. */}
          <Route path="ai-spend" element={<Navigate to="/software/ai-spend" replace />} />
          <Route
            path="audit"
            element={
              <ModuleRoute module="audit">
                <AuditLog />
              </ModuleRoute>
            }
          />
          {/* Invoice import moved into Assets → Add asset; old addresses still work. */}
          <Route path="invoices" element={<Navigate to="/assets/invoices" replace />} />
          <Route path="invoices/:id" element={<LegacyInvoiceRedirect />} />
          <Route
            path="tickets"
            element={
              <ModuleRoute module="tickets">
                <Tickets />
              </ModuleRoute>
            }
          />
          <Route
            path="tickets/:id"
            element={
              <ModuleRoute module="tickets">
                <TicketDetail />
              </ModuleRoute>
            }
          />
          {/* Everyone signed in may see requests waiting for them; the API checks each request. */}
          <Route path="approvals" element={<Approvals />} />
          <Route path="approvals/:id" element={<ApprovalDetail />} />
          <Route
            path="agent-tracking"
            element={
              <AdminRoute>
                <AgentTracking />
              </AdminRoute>
            }
          />
          <Route
            path="agent-tracking/:deviceId"
            element={
              <AdminRoute>
                <AgentDeviceDetail />
              </AdminRoute>
            }
          />
          <Route path="settings" element={<Settings />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}
