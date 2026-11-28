import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import AuthGate from './components/AuthGate';
import { AuthProvider, useAuth } from './context/AuthContext';
import HelpCenterPage from './pages/HelpCenterPage';
import WorkspacePage from './pages/WorkspacePage';

function AppRoutes() {
  const { isAuthenticated } = useAuth();

  if (!isAuthenticated) {
    return <AuthGate />;
  }

  return (
    <Routes>
      <Route path="/" element={<WorkspacePage />} />
      <Route path="/help" element={<HelpCenterPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}
