export interface UserProfile {
  oid: string;
  name: string;
  email: string;
  tenant_id: string;
  role: string;
}

export interface RaceEntry {
  id: string;
  course: string;
  race_name: string;
  race_date: string;
  off_time: string;
  race_class: string;
  distance: string;
  surface: string;
  going: string;
  runners: number;
  featured_horse?: string;
  welfare_status?: string;
  created_by?: string;
  created_at?: string;
}

export interface RunnerStat {
  horse: string;
  jockey: string;
  dec_odds: number | null;
  rpr: number | null;
  implied_win_prob: number | null;
}

export interface AnalysisSummary {
  race_name: string;
  course: string;
  date: string;
  distance: string;
  going: string;
  surface: string;
  runner_count: number;
  bookmaker_overround: number | null;
  overround_margin_pct: number | null;
  market_favorite: string | null;
  favorite_odds: number | null;
  favorite_win_prob_pct: number | null;
  avg_rpr: number | null;
  top_rated_horse: string | null;
  top_rated_rpr: number | null;
  top_runners: RunnerStat[];
}

export interface RaceCardAnalysis {
  id: string;
  file_name: string;
  blob_name: string;
  size_bytes?: number;
  status: "PROCESSING" | "COMPLETED" | "FAILED";
  uploaded_by?: string;
  uploaded_by_name?: string;
  created_at?: string;
  processed_at?: string;
  processed_by?: string;
  signature_sha256?: string;
  error?: string | null;
  summary?: AnalysisSummary;
}

export interface DashboardMetrics {
  total_races: number;
  total_analyses: number;
  completed_analyses: number;
  avg_bookmaker_overround: number | null;
}
