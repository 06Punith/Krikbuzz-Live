import { Route, Routes } from "react-router-dom";

import { RequireAdmin } from "../components/auth/RequireAdmin";
import { AppLayout } from "../layouts/AppLayout";
import { AuthLayout } from "../layouts/AuthLayout";
import { AdminPage } from "../pages/AdminPage";
import { LandingPage } from "../pages/LandingPage";
import { LeaderboardPage } from "../pages/LeaderboardPage";
import { LoginPage } from "../pages/LoginPage";
import { MatchCentrePage } from "../pages/MatchCentrePage";
import { MatchesPage } from "../pages/MatchesPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { PredictionsPage } from "../pages/PredictionsPage";
import { ProfilePage } from "../pages/ProfilePage";
import { SignupPage } from "../pages/SignupPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<LandingPage />} />
        <Route path="matches" element={<MatchesPage />} />
        <Route path="matches/:matchId" element={<MatchCentrePage />} />
        <Route path="predictions" element={<PredictionsPage />} />
        <Route path="leaderboard" element={<LeaderboardPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="admin" element={<RequireAdmin />}>
          <Route index element={<AdminPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Route>
      <Route element={<AuthLayout />}>
        <Route path="login" element={<LoginPage />} />
        <Route path="signup" element={<SignupPage />} />
      </Route>
    </Routes>
  );
}
