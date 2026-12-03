import { BrowserRouter as Router, Routes, Route, Navigate } from "react-router";
import React from "react";
import AppLayout from "./layout/admin/AppLayout";
import RequireAuth from "./components/auth/RequireAuth";
import { ScrollToTop } from "./components/common/ScrollToTop";
import NotFound from "./components/common/NotFound";
import { ToastProvider } from "./context/ToastContext";

import SignInPage from "./pages/admin/Public/SignInPage";
import MicrosoftCallbackPage from "./pages/admin/Public/MicrosoftCallbackPage";
import DashboardPage from "./pages/admin/Dashboard/DashboardPage";
import PendingDevicesPage from "./pages/admin/Devices/PendingDevicesPage";
import AuthorizedDevicesPage from "./pages/admin/Devices/AuthorizedDevicesPage";
import DeviceNotificationsPage from "./pages/admin/Devices/DeviceNotificationsPage";
import AgentsPage from "./pages/admin/AI/AgentsPage";
import ProvidersPage from "./pages/admin/AI/ProvidersPage";
import McpToolsPage from "./pages/admin/AI/McpToolsPage";
import RolesPage from "./pages/admin/System/RolesPage";
import UserRolesPage from "./pages/admin/System/UserRolesPage";
import ConfigurationPage from "./pages/admin/System/ConfigurationPage";
import DictionaryPage from "./pages/admin/System/DictionaryPage";
import HardwareTestPage from "./pages/admin/Playground/HardwareTestPage";

class GlobalErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error("[XiaoLing Admin Error Boundary]", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center p-6 bg-gray-50 dark:bg-gray-900">
          <div className="max-w-lg w-full bg-white dark:bg-gray-800 rounded-2xl border border-red-200 dark:border-red-900/50 p-6 shadow-xl text-center">
            <div className="w-12 h-12 rounded-full bg-red-100 text-red-600 dark:bg-red-950/50 dark:text-red-400 mx-auto flex items-center justify-center mb-4 text-xl font-bold">
              !
            </div>
            <h2 className="text-xl font-bold text-gray-800 dark:text-white mb-2">
              控制台渲染发生异常
            </h2>
            <p className="text-xs text-red-500 font-mono bg-red-50 dark:bg-red-950/30 p-3 rounded-lg text-left break-all mb-4">
              {this.state.error?.message || "未知错误"}
            </p>
            <button
              onClick={() => {
                localStorage.clear();
                window.location.href = "/signin";
              }}
              className="px-4 py-2 bg-brand-500 hover:bg-brand-600 text-white rounded-xl text-sm font-medium transition"
            >
              清除缓存并返回登录
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  return (
    <GlobalErrorBoundary>
      <ToastProvider>
        <Router>
          <ScrollToTop />
          <Routes>
            <Route path="/signin" element={<SignInPage />} />
            <Route path="/auth/callback" element={<MicrosoftCallbackPage />} />

            <Route element={<RequireAuth />}>
              <Route element={<AppLayout />}>
                <Route index path="/" element={<DashboardPage />} />
                <Route path="/devices" element={<Navigate to="/devices/list" replace />} />
                <Route path="/devices/pending" element={<PendingDevicesPage />} />
                <Route path="/devices/list" element={<AuthorizedDevicesPage />} />
                <Route path="/devices/notifications" element={<DeviceNotificationsPage />} />
                <Route path="/ai/agents" element={<AgentsPage />} />
                <Route path="/ai/providers" element={<ProvidersPage />} />
                <Route path="/ai/mcp-tools" element={<McpToolsPage />} />
                <Route path="/playground" element={<Navigate to="/playground/hardware-test" replace />} />
                <Route path="/playground/hardware-test" element={<HardwareTestPage />} />
                <Route path="/system/roles" element={<RolesPage />} />
                <Route path="/system/user-roles" element={<UserRolesPage />} />
                <Route path="/system/access-control" element={<Navigate to="/system/roles" replace />} />
                <Route path="/system/configurations" element={<ConfigurationPage />} />
                <Route path="/system/dictionaries" element={<DictionaryPage />} />
              </Route>
            </Route>

            <Route path="*" element={<NotFound />} />
          </Routes>
        </Router>
      </ToastProvider>
    </GlobalErrorBoundary>
  );
}
