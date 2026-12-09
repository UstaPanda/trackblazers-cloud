import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AccountInfo, InteractionRequiredAuthError } from "@azure/msal-browser";
import { trackEvent } from "./analytics";
import { api } from "./api";
import { isEntraConfigured, loginRequest, msalInstance } from "./authConfig";
import {
  DashboardMetrics,
  RaceCardAnalysis,
  RaceEntry,
  UserProfile,
} from "./types";

type ActiveTab = "races" | "analyzer";

const EMPTY_RACE_FORM = {
  course: "York (GB)",
  race_name: "Ebor City Stayers Stakes",
  race_date: "2026-12-12",
  off_time: "15:45",
  race_class: "Listed",
  distance: "10f (2,012m)",
  surface: "Turf",
  going: "Good",
  runners: 9,
  featured_horse: "Liberated Lad (GB)",
  welfare_status: "OPTIMAL REST",
};

export default function App() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [activeTab, setActiveTab] = useState<ActiveTab>("races");

  const [msalReady, setMsalReady] = useState(false);
  const [account, setAccount] = useState<AccountInfo | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);

  const [dashboard, setDashboard] = useState<DashboardMetrics | null>(null);
  const [races, setRaces] = useState<RaceEntry[]>([]);
  const [analyses, setAnalyses] = useState<RaceCardAnalysis[]>([]);
  const [searchQuery, setSearchQuery] = useState("");

  const [showAddForm, setShowAddForm] = useState(false);
  const [raceForm, setRaceForm] = useState(EMPTY_RACE_FORM);

  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        await msalInstance.initialize();
        const redirectResult = await msalInstance.handleRedirectPromise();
        const existing =
          redirectResult?.account || msalInstance.getAllAccounts()[0] || null;
        if (mounted) {
          if (existing) {
            msalInstance.setActiveAccount(existing);
            setAccount(existing);
          }
          setMsalReady(true);
        }
      } catch (err) {
        if (mounted) {
          setErrorMsg(
            err instanceof Error ? err.message : "Failed to initialize Entra ID."
          );
          setMsalReady(true);
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const acquireToken = useCallback(async (): Promise<string> => {
    const active = account || msalInstance.getActiveAccount();
    if (!active) {
      throw new Error("Please sign in with Microsoft Entra ID first.");
    }
    try {
      const resp = await msalInstance.acquireTokenSilent({
        ...loginRequest,
        account: active,
      });
      return resp.accessToken;
    } catch (err) {
      if (err instanceof InteractionRequiredAuthError) {
        const resp = await msalInstance.acquireTokenPopup({
          ...loginRequest,
          account: active,
        });
        return resp.accessToken;
      }
      throw err;
    }
  }, [account]);

  const refreshAll = useCallback(async () => {
    if (!account) return;
    setErrorMsg(null);
    try {
      const token = await acquireToken();
      const [meRes, dashRes, racesRes, analysesRes] = await Promise.all([
        api.getMe(token),
        api.getDashboard(token),
        api.listRaces(token),
        api.listAnalyses(token),
      ]);
      setProfile(meRes);
      setDashboard(dashRes);
      setRaces(racesRes.races);
      setAnalyses(analysesRes.analyses);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to load data from Azure API."
      );
    }
  }, [account, acquireToken]);

  useEffect(() => {
    if (account && msalReady) {
      refreshAll();
    }
  }, [account, msalReady, refreshAll]);

  // Auto-poll Firestore via Azure API while any uploaded CSV is still PROCESSING in Azure Function
  const hasProcessing = useMemo(
    () => analyses.some((a) => a.status === "PROCESSING"),
    [analyses]
  );

  useEffect(() => {
    if (!account || !hasProcessing) return;
    const timer = window.setInterval(() => {
      refreshAll();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [account, hasProcessing, refreshAll]);

  const handleSignIn = async () => {
    setErrorMsg(null);
    if (!isEntraConfigured) {
      setErrorMsg(
        "Microsoft Entra ID Client ID is not configured (set VITE_ENTRA_CLIENT_ID)."
      );
      return;
    }
    try {
      const result = await msalInstance.loginPopup(loginRequest);
      if (result.account) {
        msalInstance.setActiveAccount(result.account);
        setAccount(result.account);
        trackEvent("entra_sign_in", { method: "microsoft_entra_id" });
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Entra ID sign-in failed.");
    }
  };

  const handleSignOut = async () => {
    setProfile(null);
    setAccount(null);
    setRaces([]);
    setAnalyses([]);
    setDashboard(null);
    await msalInstance.logoutPopup().catch(() => {
      msalInstance.clearCache();
    });
  };

  const handleSeedRaces = async () => {
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const token = await acquireToken();
      const res = await api.seedRaces(token);
      trackEvent("seed_sample_races", { seeded_count: res.seeded });
      setInfoMsg(
        res.seeded > 0
          ? `Seeded ${res.seeded} official TrackBlazer racecards into GCP Firestore.`
          : "Racecards already exist in GCP Firestore."
      );
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Seeding failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateRace = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const token = await acquireToken();
      await api.createRace(token, {
        ...raceForm,
        runners: Number(raceForm.runners),
      });
      trackEvent("create_race_entry", {
        course: raceForm.course,
        surface: raceForm.surface,
      });
      setShowAddForm(false);
      setRaceForm(EMPTY_RACE_FORM);
      setInfoMsg("Race scheduled and persisted in Google Cloud Firestore.");
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create race.");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteRace = async (race: RaceEntry) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const token = await acquireToken();
      await api.deleteRace(token, race.id);
      trackEvent("delete_race_entry", { course: race.course });
      setInfoMsg(`Removed '${race.race_name}' from GCP Firestore.`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const token = await acquireToken();
      await api.uploadRaceCard(token, file);
      trackEvent("upload_race_card", {
        file_name: file.name,
        file_size_bytes: file.size,
      });
      setInfoMsg(
        `Uploaded '${file.name}' to Private Azure Blob Storage — Azure Function triggered automatically.`
      );
      setActiveTab("analyzer");
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "CSV upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  };

  const handleDownloadSas = async (analysis: RaceCardAnalysis) => {
    setErrorMsg(null);
    try {
      const token = await acquireToken();
      const res = await api.getDownloadUrl(token, analysis.id);
      trackEvent("download_sas_csv", { file_name: analysis.file_name });
      window.open(res.download_url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to generate SAS download URL."
      );
    }
  };

  const filteredRaces = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return races;
    return races.filter(
      (r) =>
        r.course.toLowerCase().includes(q) ||
        r.race_name.toLowerCase().includes(q) ||
        (r.featured_horse || "").toLowerCase().includes(q)
    );
  }, [races, searchQuery]);

  return (
    <div>
      {/* Top Architectural Bar */}
      <header className="tb-topbar">
        <div className="tb-topbar-inner">
          <div className="tb-brand">
            <div className="tb-logo-box">TB</div>
            <div>
              <div className="tb-brand-title">TRACKBLAZER CLOUD</div>
              <div className="tb-brand-sub">
                LINEAGE &amp; RACECARD REGISTRY
              </div>
            </div>
          </div>

          {account && (
            <nav className="tb-nav" aria-label="Primary">
              <button
                type="button"
                className={`tb-nav-btn ${activeTab === "races" ? "active" : ""}`}
                onClick={() => setActiveTab("races")}
              >
                Racecards Registry
              </button>
              <button
                type="button"
                className={`tb-nav-btn ${activeTab === "analyzer" ? "active" : ""}`}
                onClick={() => setActiveTab("analyzer")}
              >
                Racecard CSV Analyzer
              </button>
            </nav>
          )}

          <div className="tb-actions">
            <button
              type="button"
              className="tb-btn-outline-light"
              onClick={() => setTheme(theme === "light" ? "dark" : "light")}
            >
              {theme === "light" ? "Dark Mode" : "Light Mode"}
            </button>
            {account ? (
              <button
                type="button"
                className="tb-btn-steward"
                onClick={handleSignOut}
              >
                [SIGN OUT]
              </button>
            ) : (
              <button
                type="button"
                className="tb-btn-steward"
                onClick={handleSignIn}
                disabled={!msalReady}
              >
                [STEWARD SIGN IN]
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Steward Mode Active Bar (Entra ID Verified) */}
      {account && (
        <div className="tb-steward-bar">
          <div className="tb-steward-inner">
            <div className="tb-steward-meta">
              <span className="tb-steward-pill">STEWARD MODE</span>
              <span>
                Signed in as <strong>{profile?.name || account.name}</strong> (
                {profile?.email || account.username})
              </span>
            </div>
            <div className="tb-mono">
              Entra ID verified
            </div>
          </div>
        </div>
      )}

      <main className="tb-container">
        {errorMsg && <div className="tb-alert tb-alert-error">{errorMsg}</div>}
        {infoMsg && <div className="tb-alert tb-alert-info">{infoMsg}</div>}

        {!account ? (
          /* Unauthenticated Landing Panel */
          <section className="tb-panel accent-amber">
            <h1 className="tb-h1">
              THOROUGHBRED RACECARDS &amp; MARKET ANALYTICS
            </h1>
            <p className="tb-sub" style={{ maxWidth: 740, marginTop: 10 }}>
              Manage scheduled races, inspect declared fields, and upload
              racecard CSV sheets to compute bookmaker overround, implied win
              probabilities, and RPR summaries.
            </p>

            <div style={{ marginTop: 22, display: "flex", gap: 12, flexWrap: "wrap" }}>
              <button
                type="button"
                className="tb-btn tb-btn-primary"
                onClick={handleSignIn}
                disabled={!msalReady}
              >
                Sign in with Microsoft →
              </button>
              <a
                href="/catterick_scotton_handicap.csv"
                download
                className="tb-btn tb-btn-secondary"
              >
                Download Sample CSV
              </a>
            </div>

            <div className="tb-arch-strip">
              <div className="tb-arch-card">
                <div className="tb-kpi-label">Racecard Registry</div>
                <div style={{ fontWeight: 700, marginTop: 4 }}>
                  Schedules &amp; Welfare Status
                </div>
                <div className="tb-kpi-note">
                  Add, filter, and manage upcoming racecards stored in Firestore.
                </div>
              </div>
              <div className="tb-arch-card">
                <div className="tb-kpi-label">CSV Analyzer</div>
                <div style={{ fontWeight: 700, marginTop: 4 }}>
                  Automated Overround &amp; RPR
                </div>
                <div className="tb-kpi-note">
                  Uploaded racecards are processed asynchronously when saved to storage.
                </div>
              </div>
              <div className="tb-arch-card">
                <div className="tb-kpi-label">Access Control</div>
                <div style={{ fontWeight: 700, marginTop: 4 }}>
                  Microsoft Entra ID
                </div>
                <div className="tb-kpi-note">
                  Steward sign-in required for registry changes and file uploads.
                </div>
              </div>
            </div>
          </section>
        ) : (
          <>
            {/* KPI Strip */}
            <section className="tb-kpi-grid">
              <div className="tb-kpi">
                <div className="tb-kpi-label">Scheduled Races</div>
                <div className="tb-kpi-value">{dashboard?.total_races ?? races.length}</div>
                <div className="tb-kpi-note">Active declarations</div>
              </div>
              <div className="tb-kpi teal">
                <div className="tb-kpi-label">Racecards Analyzed</div>
                <div className="tb-kpi-value">
                  {dashboard?.completed_analyses ?? 0} /{" "}
                  {dashboard?.total_analyses ?? analyses.length}
                </div>
                <div className="tb-kpi-note">Completed CSV reports</div>
              </div>
              <div className="tb-kpi amber">
                <div className="tb-kpi-label">Avg Market Overround</div>
                <div className="tb-kpi-value">
                  {dashboard?.avg_bookmaker_overround
                    ? `${dashboard.avg_bookmaker_overround.toFixed(3)}x`
                    : "—"}
                </div>
                <div className="tb-kpi-note">Sum of 1 / decimal odds</div>
              </div>
            </section>

            {/* TAB 1: RACECARDS REGISTRY */}
            {activeTab === "races" && (
              <section className="tb-panel">
                <div className="tb-panel-header">
                  <div>
                    <h2 className="tb-h2">Scheduled Racecards</h2>
                    <p className="tb-sub">
                      Official meeting schedule, surface conditions, and welfare status.
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="tb-btn tb-btn-secondary"
                      onClick={handleSeedRaces}
                      disabled={busy}
                    >
                      Seed Sample Races
                    </button>
                    <button
                      type="button"
                      className="tb-btn tb-btn-amber"
                      onClick={() => setShowAddForm((prev) => !prev)}
                    >
                      {showAddForm ? "Close Form" : "+ Schedule Race"}
                    </button>
                  </div>
                </div>

                {showAddForm && (
                  <form
                    onSubmit={handleCreateRace}
                    style={{
                      padding: 18,
                      marginBottom: 18,
                      background: "var(--bg-subtle)",
                      border: "1px solid var(--border-strong)",
                    }}
                  >
                    <div className="tb-form-grid">
                      <div className="tb-field">
                        <label>Course</label>
                        <input
                          required
                          value={raceForm.course}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, course: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Race Title</label>
                        <input
                          required
                          value={raceForm.race_name}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, race_name: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Date</label>
                        <input
                          type="date"
                          required
                          value={raceForm.race_date}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, race_date: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Off Time</label>
                        <input
                          type="time"
                          required
                          value={raceForm.off_time}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, off_time: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Class</label>
                        <input
                          value={raceForm.race_class}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, race_class: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Distance</label>
                        <input
                          required
                          value={raceForm.distance}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, distance: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Surface</label>
                        <select
                          value={raceForm.surface}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, surface: e.target.value })
                          }
                        >
                          <option value="Turf">Turf</option>
                          <option value="All Weather">All Weather</option>
                          <option value="Dirt">Dirt</option>
                        </select>
                      </div>
                      <div className="tb-field">
                        <label>Going</label>
                        <input
                          value={raceForm.going}
                          onChange={(e) =>
                            setRaceForm({ ...raceForm, going: e.target.value })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Declared Runners</label>
                        <input
                          type="number"
                          min={2}
                          max={40}
                          required
                          value={raceForm.runners}
                          onChange={(e) =>
                            setRaceForm({
                              ...raceForm,
                              runners: Number(e.target.value),
                            })
                          }
                        />
                      </div>
                      <div className="tb-field">
                        <label>Featured Horse</label>
                        <input
                          value={raceForm.featured_horse}
                          onChange={(e) =>
                            setRaceForm({
                              ...raceForm,
                              featured_horse: e.target.value,
                            })
                          }
                        />
                      </div>
                    </div>
                    <button
                      type="submit"
                      className="tb-btn tb-btn-primary"
                      disabled={busy}
                    >
                      {busy ? "Saving to Firestore..." : "Save Official Racecard"}
                    </button>
                  </form>
                )}

                <div style={{ marginBottom: 14 }}>
                  <input
                    type="search"
                    placeholder="Filter by course, race title, or featured horse..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    style={{
                      width: "100%",
                      maxWidth: 460,
                      minHeight: 40,
                      padding: "8px 12px",
                      border: "1px solid var(--border-strong)",
                      background: "var(--bg-surface)",
                      color: "var(--ink-primary)",
                      borderRadius: "2px",
                    }}
                  />
                </div>

                <div className="tb-table-wrap">
                  <table className="tb-table">
                    <thead>
                      <tr>
                        <th>Off Time &amp; Course</th>
                        <th>Race Title &amp; Conditions</th>
                        <th>Surface &amp; Going</th>
                        <th>Featured Horse &amp; Welfare</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredRaces.length === 0 ? (
                        <tr>
                          <td colSpan={5} style={{ textAlign: "center", padding: 28 }}>
                            No races recorded yet. Click{" "}
                            <strong>Seed Sample Races</strong> or{" "}
                            <strong>+ Schedule Race</strong> to persist records into GCP
                            Firestore.
                          </td>
                        </tr>
                      ) : (
                        filteredRaces.map((r) => (
                          <tr key={r.id}>
                            <td>
                              <strong>{r.off_time}</strong> {r.course}
                              <div className="tb-kpi-note tb-mono">{r.race_date}</div>
                            </td>
                            <td>
                              <strong>{r.race_name}</strong>
                              <div className="tb-kpi-note">
                                {r.race_class} · {r.distance} · {r.runners} Runners
                              </div>
                            </td>
                            <td>
                              <span className="tb-badge tb-badge-blue">{r.surface}</span>
                              <div className="tb-kpi-note" style={{ marginTop: 4 }}>
                                Going: {r.going}
                              </div>
                            </td>
                            <td>
                              <div>{r.featured_horse || "—"}</div>
                              <span
                                className="tb-badge tb-badge-teal"
                                style={{ marginTop: 4 }}
                              >
                                [{r.welfare_status || "OPTIMAL REST"}]
                              </span>
                            </td>
                            <td>
                              <button
                                type="button"
                                className="tb-btn tb-btn-danger"
                                onClick={() => handleDeleteRace(r)}
                                disabled={busy}
                              >
                                Remove
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            )}

            {/* TAB 2: RACECARD CSV ANALYZER */}
            {activeTab === "analyzer" && (
              <>
                <section className="tb-panel accent-teal">
                  <div className="tb-panel-header">
                    <div>
                      <h2 className="tb-h2">Racecard CSV Analyzer</h2>
                      <p className="tb-sub">
                        Upload a racecard CSV to compute bookmaker overround, implied win
                        probabilities, and RPR summary ratings.
                      </p>
                    </div>
                  </div>

                  <div className="tb-upload-box">
                    <div>
                      <strong>Upload Racecard CSV</strong>
                      <div className="tb-kpi-note">
                        Max 2 MB · UTF-8 CSV with <code>horse</code>, <code>dec</code>,{" "}
                        <code>rpr</code> columns.
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                      <a
                        href="/catterick_scotton_handicap.csv"
                        download
                        className="tb-btn tb-btn-secondary"
                      >
                        Download Sample CSV
                      </a>
                      <label className="tb-btn tb-btn-primary">
                        {uploading ? "Uploading to Private Blob..." : "Select & Upload CSV"}
                        <input
                          ref={fileInputRef}
                          type="file"
                          accept=".csv,text/csv"
                          onChange={handleFileUpload}
                          disabled={uploading}
                          style={{ display: "none" }}
                        />
                      </label>
                    </div>
                  </div>
                </section>

                {analyses.length === 0 ? (
                  <section className="tb-panel">
                    <p className="tb-sub">
                      No racecards uploaded yet. Download the sample Catterick CSV above
                      and upload it to watch the event-driven serverless pipeline run live.
                    </p>
                  </section>
                ) : (
                  analyses.map((a) => (
                    <section key={a.id} className="tb-panel">
                      <div className="tb-panel-header">
                        <div>
                          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                            <h3 className="tb-h2">
                              {a.summary?.race_name || a.file_name}
                            </h3>
                            {a.status === "COMPLETED" && (
                              <span className="tb-badge tb-badge-teal">[COMPLETED]</span>
                            )}
                            {a.status === "PROCESSING" && (
                              <span className="tb-badge tb-badge-amber">
                                [PROCESSING IN AZURE FUNCTION...]
                              </span>
                            )}
                            {a.status === "FAILED" && (
                              <span className="tb-badge tb-badge-danger">[FAILED]</span>
                            )}
                          </div>
                          <div className="tb-kpi-note tb-mono" style={{ marginTop: 4 }}>
                            File: {a.file_name} · Uploaded by {a.uploaded_by}
                            {a.summary
                              ? ` · ${a.summary.course} (${a.summary.date}) · ${a.summary.distance} · Going: ${a.summary.going}`
                              : ""}
                          </div>
                        </div>

                        <button
                          type="button"
                          className="tb-btn tb-btn-secondary"
                          onClick={() => handleDownloadSas(a)}
                        >
                          Download Private CSV (5-min SAS)
                        </button>
                      </div>

                      {a.status === "FAILED" && a.error && (
                        <div className="tb-alert tb-alert-error">{a.error}</div>
                      )}

                      {a.status === "COMPLETED" && a.summary && (
                        <>
                          <div className="tb-kpi-grid" style={{ marginBottom: 16 }}>
                            <div className="tb-kpi">
                              <div className="tb-kpi-label">Runners Parsed</div>
                              <div className="tb-kpi-value">{a.summary.runner_count}</div>
                            </div>
                            <div className="tb-kpi amber">
                              <div className="tb-kpi-label">Bookmaker Overround</div>
                              <div className="tb-kpi-value">
                                {a.summary.bookmaker_overround?.toFixed(3) ?? "—"}
                              </div>
                              <div className="tb-kpi-note">
                                {a.summary.overround_margin_pct !== null
                                  ? `+${a.summary.overround_margin_pct}% implied margin`
                                  : ""}
                              </div>
                            </div>
                            <div className="tb-kpi teal">
                              <div className="tb-kpi-label">Market Favorite</div>
                              <div className="tb-kpi-value" style={{ fontSize: 18, paddingTop: 6 }}>
                                {a.summary.market_favorite || "—"}
                              </div>
                              <div className="tb-kpi-note">
                                Odds {a.summary.favorite_odds ?? "—"} ·{" "}
                                {a.summary.favorite_win_prob_pct ?? "—"}% implied
                              </div>
                            </div>
                            <div className="tb-kpi blue">
                              <div className="tb-kpi-label">Avg / Top RPR Rating</div>
                              <div className="tb-kpi-value" style={{ fontSize: 20, paddingTop: 4 }}>
                                {a.summary.avg_rpr ?? "—"} / {a.summary.top_rated_rpr ?? "—"}
                              </div>
                              <div className="tb-kpi-note">
                                Top: {a.summary.top_rated_horse || "—"}
                              </div>
                            </div>
                          </div>

                          <div className="tb-table-wrap">
                            <table className="tb-table">
                              <thead>
                                <tr>
                                  <th>Runner</th>
                                  <th>Jockey</th>
                                  <th>Decimal Odds</th>
                                  <th>RPR</th>
                                  <th style={{ minWidth: 200 }}>
                                    Normalized Implied Win Prob
                                  </th>
                                </tr>
                              </thead>
                              <tbody>
                                {a.summary.top_runners.map((runner) => (
                                  <tr key={runner.horse}>
                                    <td>
                                      <strong>{runner.horse}</strong>
                                    </td>
                                    <td>{runner.jockey}</td>
                                    <td className="tb-mono">
                                      {runner.dec_odds?.toFixed(2) ?? "—"}
                                    </td>
                                    <td className="tb-mono">{runner.rpr ?? "—"}</td>
                                    <td>
                                      <div className="tb-mono">
                                        {runner.implied_win_prob !== null
                                          ? `${runner.implied_win_prob.toFixed(2)}%`
                                          : "—"}
                                      </div>
                                      {runner.implied_win_prob !== null && (
                                        <div className="tb-prob-bar-track">
                                          <div
                                            className="tb-prob-bar-fill"
                                            style={{
                                              width: `${Math.min(
                                                100,
                                                runner.implied_win_prob * 2
                                              )}%`,
                                            }}
                                          />
                                        </div>
                                      )}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>

                          {a.signature_sha256 && (
                            <div className="tb-kpi-note tb-mono" style={{ marginTop: 10 }}>
                              Key Vault HMAC-SHA256 Digest: {a.signature_sha256.slice(0, 28)}…
                              · Processed by: {a.processed_by}
                            </div>
                          )}
                        </>
                      )}
                    </section>
                  ))
                )}
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}
