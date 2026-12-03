import { Navigate, Outlet, useLocation } from "react-router";
import { isAuthenticated } from "../../services/apiClient";

export default function RequireAuth() {
  const location = useLocation();

  if (!isAuthenticated()) {
    return <Navigate to="/signin" replace state={{ from: location }} />;
  }

  return <Outlet />;
}
