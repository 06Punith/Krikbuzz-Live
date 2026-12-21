export type UserRole = "fan" | "admin";

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  role: UserRole;
}

export interface AuthResponse {
  token: string;
  token_type: string;
  expires_in: number;
  user: AuthUser;
}

export interface SignupInput {
  email: string;
  password: string;
  name: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface MatchTeamSummary {
  name: string;
  short_name: string;
  runs?: number;
  wickets?: number;
  overs?: string;
}

/**
 * Shape returned by GET /api/matches. Live score fields are optional in the
 * foundation phase; the match centre renders them only when present.
 */
export interface MatchSummary {
  id: string;
  name: string;
  status: string;
  format: string;
  is_simulated: boolean;
  teams?: MatchTeamSummary[];
  current_innings?: number;
  run_rate?: number;
  last_event_at?: string | null;
}

export interface UserRoleCounts {
  total: number;
  fans: number;
  admins: number;
}

export interface AdminOverview {
  users: UserRoleCounts;
  environment: string;
  server_time_utc: string;
}
