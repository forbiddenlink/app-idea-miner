import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Clock,
  Download,
  LightbulbIcon,
  Play,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import AssaySlip from "@/components/AssaySlip";
import ClusterCard from "@/components/ClusterCard";
import DataFreshness from "@/components/DataFreshness";
import { EmptyClusterList, ErrorState } from "@/components/EmptyStates";
import StatCard from "@/components/StatCard";
import { Button } from "@/components/ui/button";
import { formatVerdict } from "@/utils/verdict";
import { useAuth } from "@/contexts/AuthContext";
import { useGlobalToast } from "@/contexts/ToastContext";
import { apiClient } from "@/services/api";
import { Cluster, Opportunity } from "@/types";
import { useRefreshSettings } from "./Settings";

function getGradeColor(grade: string): string {
  switch (grade) {
    case "A":
      return "text-grade-a";
    case "B":
      return "text-grade-b-fg";
    case "C":
      return "text-grade-c";
    case "D":
      return "text-grade-d";
    case "F":
      return "text-grade-f";
    default:
      return "text-muted-foreground";
  }
}

function timeAgo(dateString: string | null | undefined): string {
  if (!dateString) return "";
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return "just now";
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

function getSentimentTrend(value: number): "up" | "down" | "neutral" {
  if (value > 0) return "up";
  if (value < 0) return "down";
  return "neutral";
}

interface StatItem {
  name: string;
  value: string;
  trend?: "up" | "down" | "neutral";
  trendValue?: string;
  change?: string;
}

function buildStats(
  summary: ReturnType<typeof apiClient.getAnalyticsSummary> extends Promise<
    infer T
  >
    ? T
    : never,
): StatItem[] {
  return [
    {
      name: "Total Clusters",
      value: summary.overview.total_clusters.toString(),
      trend: summary.trending.new_clusters_this_week > 0 ? "up" : "neutral",
      trendValue:
        summary.trending.new_clusters_this_week > 0
          ? `+${summary.trending.new_clusters_this_week}`
          : undefined,
      change: "this week",
    },
    {
      name: "Ideas Analyzed",
      value: summary.overview.total_ideas.toString(),
      trend: summary.trending.new_ideas_today > 0 ? "up" : "neutral",
      trendValue:
        summary.trending.new_ideas_today > 0
          ? `+${summary.trending.new_ideas_today}`
          : undefined,
      change: "today",
    },
    {
      name: "Posts Ingested",
      value: summary.overview.total_posts.toString(),
      change: "from multiple sources",
    },
    {
      name: "Avg Sentiment",
      value: summary.overview.avg_sentiment.toFixed(2),
      trend: getSentimentTrend(summary.overview.avg_sentiment),
      change: `${summary.sentiment_distribution.positive} positive`,
    },
  ];
}

function StatsGrid({
  summary,
  isLoading,
  error,
  onRetry,
}: Readonly<{
  summary:
    | (ReturnType<typeof apiClient.getAnalyticsSummary> extends Promise<infer T>
        ? T
        : never)
    | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry?: () => void;
}>) {
  if (isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {["stat-a", "stat-b", "stat-c", "stat-d"].map((id) => (
          <div key={id} className="card h-32 animate-pulse bg-muted/45" />
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <ErrorState
        error="Failed to load dashboard stats. Please try again."
        onRetry={onRetry}
      />
    );
  }

  const stats = summary ? buildStats(summary) : [];

  return (
    <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
      {stats.map((stat) => (
        <StatCard key={stat.name} {...stat} />
      ))}
    </div>
  );
}

function TrendingClusters({
  clusters,
  isLoading,
  error,
  onRetry,
}: Readonly<{
  clusters: Cluster[] | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
}>) {
  if (isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {["cluster-a", "cluster-b", "cluster-c"].map((id) => (
          <div key={id} className="card h-48 animate-pulse bg-muted/45" />
        ))}
      </div>
    );
  }

  if (error && !clusters) {
    return (
      <ErrorState
        error="Failed to load clusters. Please try again."
        onRetry={onRetry}
      />
    );
  }

  if (!clusters || clusters.length === 0) {
    return (
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        <div className="col-span-full">
          <EmptyClusterList />
        </div>
      </div>
    );
  }

  return (
    <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
      {clusters.map((cluster: Cluster) => (
        <ClusterCard key={cluster.id} cluster={cluster} />
      ))}
    </div>
  );
}

export default function Dashboard() {
  const queryClient = useQueryClient();
  const toast = useGlobalToast();
  const { user } = useAuth();
  const { enabled: autoRefresh, interval: refreshInterval } =
    useRefreshSettings();
  const [isRefreshing, setIsRefreshing] = useState(false);

  const handleRefresh = async () => {
    setIsRefreshing(true);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["analytics", "summary"] }),
      queryClient.invalidateQueries({ queryKey: ["clusters"] }),
      queryClient.invalidateQueries({ queryKey: ["opportunities"] }),
      queryClient.invalidateQueries({ queryKey: ["ideas", "recent"] }),
    ]);
    setTimeout(() => setIsRefreshing(false), 1000);
  };

  // Queries with auto-refresh polling
  const {
    data: summary,
    isLoading: summaryLoading,
    error: summaryError,
    dataUpdatedAt: summaryUpdatedAt,
    isRefetching: summaryRefetching,
  } = useQuery({
    queryKey: ["analytics", "summary"],
    queryFn: () => apiClient.getAnalyticsSummary(),
    refetchInterval: autoRefresh ? refreshInterval : false,
  });

  const {
    data: clustersData,
    isLoading: clustersLoading,
    error: clustersError,
  } = useQuery({
    queryKey: ["clusters", { sort_by: "trend", limit: 6 }],
    queryFn: async () => {
      const res = await apiClient.getClusters({
        sort_by: "trend",
        order: "desc",
        limit: 6,
      });
      return res.clusters;
    },
    refetchInterval: autoRefresh ? refreshInterval * 2 : false,
  });

  const {
    data: opportunitiesData,
    isLoading: opportunitiesLoading,
    error: opportunitiesError,
  } = useQuery({
    queryKey: ["opportunities", { sort_by: "score", limit: 3 }],
    queryFn: () => apiClient.getOpportunities({ sort_by: "score", limit: 3 }),
    refetchInterval: autoRefresh ? refreshInterval * 2 : false,
  });

  const { data: recentIdeasData, error: recentIdeasError } = useQuery({
    queryKey: ["ideas", "recent"],
    queryFn: () =>
      apiClient.getIdeas({ sort_by: "date", order: "desc", limit: 5 }),
    refetchInterval: autoRefresh ? refreshInterval * 2 : false,
  });

  // Mutations for quick actions
  const ingestMutation = useMutation({
    mutationFn: () => apiClient.triggerIngestion(),
    onSuccess: () => {
      toast.success("Ingestion job started successfully!");
      queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
    onError: () => {
      toast.error("Failed to start ingestion. Check server status.");
    },
  });

  const clusterMutation = useMutation({
    mutationFn: () => apiClient.triggerClustering(),
    onSuccess: () => {
      toast.success("Clustering job started successfully!");
      queryClient.invalidateQueries({ queryKey: ["clusters"] });
      queryClient.invalidateQueries({ queryKey: ["opportunities"] });
    },
    onError: () => {
      toast.error("Failed to start clustering. Check server status.");
    },
  });

  const topOpportunities = opportunitiesData?.opportunities || [];
  const recentIdeas = recentIdeasData?.ideas || [];

  return (
    <div className="app-page">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="section-kicker">Overview</p>
          <h1 className="mt-1 text-2xl sm:text-3xl">Dashboard</h1>
          <p className="mt-1 text-muted-foreground">
            Discover validated app opportunities from real user needs.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {summaryUpdatedAt > 0 && (
            <DataFreshness
              dataUpdatedAt={summaryUpdatedAt}
              isRefetching={summaryRefetching}
              onRefresh={handleRefresh}
            />
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={handleRefresh}
            disabled={isRefreshing}
          >
            <RefreshCw
              className={`mr-2 h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`}
            />
            Refresh
          </Button>
        </div>
      </div>

      {/* Signature: the top-scored opportunity, as the miner itself scores it */}
      {opportunitiesError && !opportunitiesData ? (
        <ErrorState
          error="Failed to load opportunities. Please try again."
          onRetry={handleRefresh}
        />
      ) : (
        <AssaySlip
          opportunity={topOpportunities[0]}
          isLoading={opportunitiesLoading}
        />
      )}

      {/* Stats Grid */}
      <StatsGrid
        summary={summary}
        isLoading={summaryLoading}
        error={summaryError}
        onRetry={handleRefresh}
      />

      {/* Quick Actions */}
      <div className="card p-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className="section-kicker mr-2">Quick Actions</span>
          {/* The jobs API accepts these from admins only (require_operator). */}
          {user?.is_admin && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => ingestMutation.mutate()}
                disabled={ingestMutation.isPending}
              >
                <Play
                  className={`mr-2 h-4 w-4 ${ingestMutation.isPending ? "animate-pulse" : ""}`}
                />
                {ingestMutation.isPending ? "Ingesting…" : "Run Ingestion"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => clusterMutation.mutate()}
                disabled={clusterMutation.isPending}
              >
                <RefreshCw
                  className={`mr-2 h-4 w-4 ${clusterMutation.isPending ? "animate-spin" : ""}`}
                />
                {clusterMutation.isPending ? "Clustering…" : "Re-cluster"}
              </Button>
            </>
          )}
          <Button asChild variant="outline" size="sm">
            <Link to="/opportunities">
              <Sparkles className="mr-2 h-4 w-4" />
              View Opportunities
            </Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link to="/ideas">
              <Download className="mr-2 h-4 w-4" />
              Export Data
            </Link>
          </Button>
        </div>
      </div>

      {/* Top Opportunities Preview */}
      {topOpportunities.length > 0 && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div className="space-y-1">
              <h2 className="text-2xl font-semibold flex items-center gap-2">
                <Sparkles className="h-5 w-5 text-primary" />
                Top Opportunities
              </h2>
              <p className="text-sm text-muted-foreground">
                Highest-scoring market opportunities by validation signals.
              </p>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to="/opportunities">
                View All <ArrowRight className="ml-1 h-4 w-4" />
              </Link>
            </Button>
          </div>

          <ol className="card divide-y divide-border">
            {topOpportunities.map((opp: Opportunity, index: number) => (
              <li key={opp.cluster_id} className="flex items-center gap-4 px-4 py-4 sm:px-6">
                <span className="w-8 font-display text-2xl text-muted-foreground" aria-hidden="true">
                  {index + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <Link
                    to={`/clusters/${opp.cluster_id}`}
                    className="focus-ring rounded-sm font-semibold hover:text-primary transition-colors line-clamp-1"
                  >
                    {opp.cluster_label}
                  </Link>
                  <p className="mt-1 text-xs text-muted-foreground line-clamp-1">
                    {formatVerdict(opp.opportunity_score.verdict)}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {opp.keywords.slice(0, 3).map((kw) => (
                      <span
                        key={kw}
                        className="rounded border border-border px-1.5 py-0.5 font-mono text-xs text-muted-foreground"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="flex-shrink-0 text-right">
                  <div
                    className={`font-display text-2xl ${getGradeColor(opp.opportunity_score.grade)}`}
                  >
                    {opp.opportunity_score.total}
                  </div>
                  <div
                    className={`font-mono text-xs ${getGradeColor(opp.opportunity_score.grade)}`}
                  >
                    Grade {opp.opportunity_score.grade}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* Recent Activity */}
      {recentIdeasError && !recentIdeasData && (
        <ErrorState
          error="Failed to load recent ideas. Please try again."
          onRetry={handleRefresh}
        />
      )}
      {recentIdeas.length > 0 && (
        <div className="space-y-4">
          <div className="space-y-1">
            <h2 className="text-2xl font-semibold flex items-center gap-2">
              <Clock className="h-5 w-5 text-muted-foreground" />
              Recent Activity
            </h2>
            <p className="text-sm text-muted-foreground">
              Latest ideas extracted from ingested posts.
            </p>
          </div>

          <div className="card divide-y divide-border">
            {recentIdeas.map((idea) => (
              <div key={idea.id} className="flex items-start gap-3 px-4 py-3">
                <div className="mt-0.5 rounded-full bg-primary/10 p-1.5">
                  <LightbulbIcon className="h-3.5 w-3.5 text-primary" />
                </div>
                <div className="flex-1 min-w-0">
                  <Link
                    to={`/ideas/${idea.id}`}
                    className="text-sm line-clamp-1 hover:text-primary transition-colors"
                  >
                    {idea.problem_statement.length > 80
                      ? `${idea.problem_statement.slice(0, 80)}…`
                      : idea.problem_statement}
                  </Link>
                  <div className="flex items-center gap-2 mt-1">
                    {idea.domain && (
                      <span className="rounded-md bg-muted/50 px-1.5 py-0.5 text-xs text-muted-foreground">
                        {idea.domain}
                      </span>
                    )}
                    <span className="text-xs text-muted-foreground">
                      Quality: {(idea.quality_score * 100).toFixed(0)}%
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {timeAgo(idea.extracted_at)}
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Top Trending Clusters */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <h2 className="text-2xl font-semibold">Trending Opportunities</h2>
            <p className="text-sm text-muted-foreground">
              High-growth clusters identified in the last 7 days.
            </p>
          </div>
          <Button asChild variant="ghost">
            <Link to="/clusters">View All</Link>
          </Button>
        </div>

        <TrendingClusters
          clusters={clustersData}
          isLoading={clustersLoading}
          error={clustersError}
          onRetry={handleRefresh}
        />
      </div>
    </div>
  );
}
