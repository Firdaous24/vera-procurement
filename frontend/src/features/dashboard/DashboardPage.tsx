import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CalendarDays,
  CheckCircle2,
  Clock3,
  Download,
  FileCheck2,
  MoreHorizontal,
  ShieldCheck,
  Timer,
  ClipboardList
} from "lucide-react";
import { useEffect, useState } from "react";
import { evaApi } from "../../api/client";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { LoadingState } from "../../components/LoadingState";
import type { ManagedActionDashboard, TenderSLAResponse } from "../../types/api";

type MetricTone = "green" | "blue" | "amber" | "red";

type Metric = {
  label: string;
  value: number;
  trend: string;
  direction: "up" | "down";
  tone: MetricTone;
  icon: typeof ClipboardList;
};

type RecentAction = {
  action: string;
  project: string;
  status: "Open" | "Completed";
  sla: "On track" | "Warning";
  updatedAt: string;
};

type TopProject = {
  reference: string;
  name: string;
  actions: number;
  percent: number;
};

const metrics: Metric[] = [
  { label: "Managed actions", value: 28, trend: "18% vs last 7 days", direction: "up", tone: "green", icon: ClipboardList },
  { label: "Open actions", value: 12, trend: "8% vs last 7 days", direction: "down", tone: "blue", icon: Clock3 },
  { label: "Completed actions", value: 16, trend: "26% vs last 7 days", direction: "up", tone: "green", icon: CheckCircle2 },
  { label: "Healthy SLA", value: 22, trend: "12% vs last 7 days", direction: "up", tone: "green", icon: ShieldCheck },
  { label: "Warning SLA", value: 3, trend: "25% vs last 7 days", direction: "down", tone: "amber", icon: Timer },
  { label: "Breached SLA", value: 1, trend: "50% vs last 7 days", direction: "down", tone: "red", icon: AlertTriangle }
];

const actionSeries = [15, 21, 26, 35, 28, 14, 21, 25, 32];
const actionDates = ["May 20", "May 21", "May 22", "May 23", "May 24", "May 25", "May 26", "May 27", ""];

const recentActions: RecentAction[] = [
  { action: "Review technical proposal", project: "PRJ-2025-014", status: "Open", sla: "On track", updatedAt: "May 27, 2025 09:30" },
  { action: "Supplier evaluation", project: "PRJ-2025-013", status: "Open", sla: "Warning", updatedAt: "May 27, 2025 08:15" },
  { action: "Contract validation", project: "PRJ-2025-011", status: "Completed", sla: "On track", updatedAt: "May 26, 2025 17:45" },
  { action: "Budget approval", project: "PRJ-2025-010", status: "Completed", sla: "On track", updatedAt: "May 26, 2025 14:20" },
  { action: "Kickoff meeting", project: "PRJ-2025-009", status: "Completed", sla: "On track", updatedAt: "May 25, 2025 11:10" }
];

const topProjects: TopProject[] = [
  { reference: "PRJ-2025-014", name: "Cybersecurity Platform", actions: 7, percent: 70 },
  { reference: "PRJ-2025-013", name: "Network Infrastructure Upgrade", actions: 5, percent: 55 },
  { reference: "PRJ-2025-012", name: "Cloud Migration", actions: 4, percent: 40 },
  { reference: "PRJ-2025-011", name: "ERP System Implementation", actions: 3, percent: 30 },
  { reference: "PRJ-2025-010", name: "IT Equipment Procurement", actions: 2, percent: 20 }
];

export function DashboardPage() {
  const [dashboard, setDashboard] = useState<ManagedActionDashboard | null>(null);
  const [sla, setSla] = useState<TenderSLAResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([evaApi.getDashboard(), evaApi.getSLAs({ limit: 5, offset: 0 })])
      .then(([dashboardData, slaData]) => {
        if (!active) return;
        setDashboard(dashboardData);
        setSla(slaData);
        setError(null);
      })
      .catch((err: Error) => {
        if (!active) return;
        setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  if (loading) return <LoadingState label="Loading tender dashboard" />;
  if (error) return <ErrorState message={error} />;
  if (!dashboard || !sla) {
    return <EmptyState title="No dashboard data" message="No managed tender action metrics are available yet." />;
  }

  return (
    <section className="admin-dashboard-page" aria-label="Administration Dashboard">
      <header className="dashboard-page-header">
        <div>
          <h1>Administration Dashboard</h1>
          <p>Monitor procurement activities, performance, and SLA health in real-time.</p>
        </div>
        <div className="dashboard-header-actions">
          <button type="button" className="date-range-button">
            <CalendarDays size={16} aria-hidden="true" />
            May 20 - May 27, 2025
          </button>
          <button type="button" className="export-report-button">
            <Download size={16} aria-hidden="true" />
            Export Report
          </button>
        </div>
      </header>

      <section className="dashboard-metric-row" aria-label="Dashboard KPI cards">
        {metrics.map((metric) => (
          <MetricCard key={metric.label} metric={metric} />
        ))}
      </section>

      <section className="dashboard-chart-grid" aria-label="Dashboard charts">
        <ActionsOverviewChart />
        <SLAHealthCard />
      </section>

      <section className="dashboard-data-grid" aria-label="Operational data">
        <RecentActionsTable />
        <TopProjectsCard />
      </section>

      <SecurityBanner />
    </section>
  );
}

function MetricCard({ metric }: { metric: Metric }) {
  const Icon = metric.icon;
  const TrendIcon = metric.direction === "up" ? ArrowUpRight : ArrowDownRight;
  return (
    <article className={`dashboard-metric-card ${metric.tone}`}>
      <span className="metric-icon" aria-hidden="true">
        <Icon size={18} />
      </span>
      <span>{metric.label}</span>
      <strong>{metric.value}</strong>
      <p className={metric.direction}>
        <TrendIcon size={14} aria-hidden="true" />
        {metric.trend}
      </p>
    </article>
  );
}

function ActionsOverviewChart() {
  const points = actionSeries.map((value, index) => {
    const x = 36 + index * 62;
    const y = 200 - ((value - 10) / 30) * 150;
    return { x, y, value };
  });
  const line = points.map((point) => `${point.x},${point.y}`).join(" ");
  const area = `36,210 ${line} ${points[points.length - 1].x},210`;

  return (
    <article className="dashboard-card actions-overview-card">
      <div className="dashboard-card-header">
        <h2>Actions Overview</h2>
        <button type="button">Last 7 days</button>
      </div>
      <svg className="actions-line-chart" viewBox="0 0 560 260" role="img" aria-label="Actions Overview line chart">
        <defs>
          <linearGradient id="actionsArea" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#35c2a1" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#35c2a1" stopOpacity="0.02" />
          </linearGradient>
        </defs>
        {[10, 20, 30, 40].map((tick) => {
          const y = 200 - ((tick - 10) / 30) * 150;
          return (
            <g key={tick}>
              <line x1="36" x2="532" y1={y} y2={y} />
              <text x="8" y={y + 4}>{tick}</text>
            </g>
          );
        })}
        <polygon points={area} fill="url(#actionsArea)" />
        <polyline points={line} />
        {points.map((point, index) => (
          <circle key={`${point.value}-${index}`} cx={point.x} cy={point.y} r="4.5" />
        ))}
        {actionDates.map((date, index) => (
          <text key={`${date}-${index}`} className="x-label" x={36 + index * 62} y="236">
            {date}
          </text>
        ))}
      </svg>
    </article>
  );
}

function SLAHealthCard() {
  return (
    <article className="dashboard-card sla-health-card">
      <div className="dashboard-card-header">
        <h2>SLA Health Overview</h2>
      </div>
      <div className="sla-health-content">
        <div className="donut-wrap" aria-label="SLA Health Overview donut chart">
          <svg viewBox="0 0 140 140" role="img" aria-label="Healthy 22, Warning 3, Breached 1">
            <circle cx="70" cy="70" r="52" />
            <circle className="healthy" cx="70" cy="70" r="52" pathLength="100" />
            <circle className="warning" cx="70" cy="70" r="52" pathLength="100" />
            <circle className="breached" cx="70" cy="70" r="52" pathLength="100" />
          </svg>
          <div>
            <strong>26</strong>
            <span>Total</span>
          </div>
        </div>
        <ul className="sla-legend" aria-label="SLA health legend">
          <li><span className="dot healthy" />Healthy <strong>22 (85%)</strong></li>
          <li><span className="dot warning" />Warning <strong>3 (11%)</strong></li>
          <li><span className="dot breached" />Breached <strong>1 (4%)</strong></li>
        </ul>
      </div>
      <button type="button" className="text-link-button">View details -&gt;</button>
    </article>
  );
}

function RecentActionsTable() {
  return (
    <article className="dashboard-card recent-actions-card" aria-label="Recent Managed Actions">
      <div className="dashboard-card-header">
        <h2>Recent Managed Actions</h2>
        <button type="button">View all -&gt;</button>
      </div>
      <div className="dashboard-table-wrap">
        <table className="recent-actions-table">
          <thead>
            <tr>
              <th>Action</th>
              <th>Related Project</th>
              <th>Status</th>
              <th>SLA</th>
              <th>Updated At</th>
              <th aria-label="Action menu" />
            </tr>
          </thead>
          <tbody>
            {recentActions.map((action) => (
              <tr key={`${action.project}-${action.action}`}>
                <td>{action.action}</td>
                <td>{action.project}</td>
                <td><span className={`status-pill ${action.status.toLowerCase()}`}>{action.status}</span></td>
                <td><span className={`sla-dot-label ${action.sla === "Warning" ? "warning" : "healthy"}`}><i />{action.sla}</span></td>
                <td>{action.updatedAt}</td>
                <td><button type="button" aria-label={`Open menu for ${action.action}`}><MoreHorizontal size={16} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

function TopProjectsCard() {
  return (
    <article className="dashboard-card top-projects-card" aria-label="Top Projects by Activity">
      <div className="dashboard-card-header">
        <h2>Top Projects by Activity</h2>
        <button type="button">View all -&gt;</button>
      </div>
      <div className="top-project-list">
        {topProjects.map((project) => (
          <div key={project.reference} className="top-project-row">
            <div>
              <strong>{project.reference}</strong>
              <span>{project.name}</span>
            </div>
            <span>{project.actions} actions</span>
            <em>{project.percent}%</em>
            <i aria-hidden="true"><b style={{ width: `${project.percent}%` }} /></i>
          </div>
        ))}
      </div>
    </article>
  );
}

function SecurityBanner() {
  return (
    <section className="dashboard-security-banner" aria-label="Security notice">
      <div>
        <span aria-hidden="true"><ShieldCheck size={20} /></span>
        <p>
          <strong>Your data is secure and confidential.</strong>
          <small>EVA uses enterprise-grade security to protect your information.</small>
        </p>
      </div>
      <button type="button">
        Security Overview -&gt;
        <FileCheck2 size={15} aria-hidden="true" />
      </button>
    </section>
  );
}
