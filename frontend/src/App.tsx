import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { DoctorDashboardPage } from "@/pages/DoctorDashboardPage";
import { DoctorNotificationsPage } from "@/pages/DoctorNotificationsPage";
import { DoctorPrescribePage } from "@/pages/DoctorPrescribePage";
import { PatientLookupPage } from "@/pages/PatientLookupPage";
import { PatientStatusPage } from "@/pages/PatientStatusPage";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Navigate to="/doctor/dashboard" replace />} />
        <Route path="/patient" element={<PatientLookupPage />} />
        <Route path="/patient/:patientId" element={<PatientStatusPage />} />
        <Route path="/doctor/dashboard" element={<DoctorDashboardPage />} />
        <Route path="/doctor/prescribe" element={<DoctorPrescribePage />} />
        <Route
          path="/doctor/notifications"
          element={<DoctorNotificationsPage />}
        />
        <Route path="*" element={<Navigate to="/doctor/dashboard" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
