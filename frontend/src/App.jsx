import React from "react";
import { Spin } from "antd";
import { BrowserRouter, HashRouter, Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "./components/Layout";

const Router = import.meta.env.VITE_GITHUB_PAGES === "true" ? HashRouter : BrowserRouter;
import ApiConnect from "./pages/ApiConnect";
import AppsAccounts from "./pages/AppsAccounts";
import Automation from "./pages/Automation";
import ChangePassword from "./pages/ChangePassword";
import Effect from "./pages/Effect";
import Funnel from "./pages/Funnel";
import Login from "./pages/Login";
import Materials from "./pages/Materials";
import Overview from "./pages/Overview";
import PivotBI from "./pages/PivotBI";
import Users from "./pages/Users";
import { AuthProvider, useAuth } from "./store/AuthContext";

function ProtectedRoutes() {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div style={{ height: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
        <Spin size="large" />
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password" replace />;
  return <AppLayout />;
}

export default function App() {
  return (
    <AuthProvider>
      <Router>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/change-password" element={<ChangePassword />} />
          <Route element={<ProtectedRoutes />}>
            <Route path="/" element={<Overview />} />
            <Route path="/bi" element={<PivotBI />} />
            <Route path="/effect" element={<Effect />} />
            <Route path="/funnel" element={<Funnel />} />
            <Route path="/materials" element={<Materials />} />
            <Route path="/automation" element={<Automation />} />
            <Route path="/api-connect" element={<ApiConnect />} />
            <Route path="/apps" element={<AppsAccounts />} />
            <Route path="/users" element={<Users />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Router>
    </AuthProvider>
  );
}
