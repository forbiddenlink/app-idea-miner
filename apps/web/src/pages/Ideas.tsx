import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Download, Filter, Search, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ErrorState } from "@/components/EmptyStates";
import { Button } from "@/components/ui/button";
import { useDebounce } from "@/hooks/useDebounce";
import { Idea, IdeaQueryParams } from "@/types";
import { IdeaCard } from "../components/IdeaCard";
import { IdeaCardSkeleton as LoadingSkeleton } from "../components/LoadingSkeleton";
import { apiClient as api } from "../services/api";

const sentimentOptions = ["positive", "neutral", "negative"];
const domainOptions = [
  "productivity",
  "health",
  "finance",
  "social",
  "education",
  "entertainment",
  "other",
];

const FILTER_PARAMS = ["search", "sentiment", "domain", "min_quality"];
/** Tailwind `xl`: from here the filters sit beside the results, not above. */
const FILTERS_BESIDE_RESULTS_PX = 1280;

type SortBy = "quality" | "date" | "sentiment";
type SortOrder = "asc" | "desc";

interface ResultsViewProps {
  showInitialLoading: boolean;
  error: Error | null;
  ideas: Idea[];
  totalIdeas: number;
  offset: number;
  limit: number;
  hasPrevPage: boolean;
  hasNextPage: boolean;
  isPlaceholderData: boolean;
  isFetching: boolean;
  clearAllFilters: () => void;
  updateParam: (
    key: string,
    value: string | undefined,
    options?: { resetOffset?: boolean },
  ) => void;
  onRetry?: () => void;
}

const parseBoundedNumber = (
  value: string | null,
  min: number,
  max: number,
  fallback: number,
): number => {
  if (value == null) return fallback;
  const parsed = Number.parseFloat(value);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.min(max, Math.max(min, parsed));
};

const parseNonNegativeInt = (value: string | null, fallback = 0): number => {
  const parsed = Number.parseInt(value || "", 10);
  if (!Number.isFinite(parsed) || parsed < 0) return fallback;
  return parsed;
};

const toCsvCell = (value: string | number): string => {
  const text = String(value);
  return `"${text.replaceAll('"', '""')}"`;
};

function IdeasResultsView(props: Readonly<ResultsViewProps>) {
  const {
    showInitialLoading,
    error,
    ideas,
    offset,
    limit,
    hasPrevPage,
    hasNextPage,
    isPlaceholderData,
    isFetching,
    clearAllFilters,
    updateParam,
    onRetry,
  } = props;

  if (showInitialLoading) {
    const skeletonKeys = [
      "idea-skeleton-1",
      "idea-skeleton-2",
      "idea-skeleton-3",
      "idea-skeleton-4",
      "idea-skeleton-5",
      "idea-skeleton-6",
    ];

    return (
      <div className="grid grid-cols-1 gap-4">
        {skeletonKeys.map((key) => (
          <LoadingSkeleton key={key} />
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <ErrorState
        error="Failed to load ideas. Please try again."
        onRetry={onRetry}
      />
    );
  }

  if (ideas.length === 0) {
    return (
      <motion.div
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        className="card p-12 text-center"
      >
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-muted">
          <Search className="h-6 w-6 text-muted-foreground" />
        </div>
        <h3 className="mt-4 text-lg font-semibold">No ideas found</h3>
        <p className="mt-2 text-muted-foreground">
          Try adjusting your filters or search query to find what you are
          looking for.
        </p>
        <Button variant="outline" className="mt-4" onClick={clearAllFilters}>
          Clear Filters
        </Button>
      </motion.div>
    );
  }

  return (
    <>
      <div className="grid grid-cols-1 gap-4">
        {ideas.map((idea: Idea) => (
          <IdeaCard key={idea.id} idea={idea} />
        ))}
      </div>

      <div className="flex items-center justify-between border-t pt-4">
        <Button
          variant="outline"
          onClick={() =>
            updateParam("offset", Math.max(0, offset - limit).toString(), {
              resetOffset: false,
            })
          }
          disabled={!hasPrevPage || isFetching}
        >
          Previous
        </Button>

        <span className="text-sm text-muted-foreground">
          Page {Math.floor(offset / limit) + 1}
        </span>

        <Button
          variant="outline"
          onClick={() =>
            updateParam("offset", (offset + limit).toString(), {
              resetOffset: false,
            })
          }
          disabled={!hasNextPage || isPlaceholderData || isFetching}
        >
          Next
        </Button>
      </div>
    </>
  );
}

export default function Ideas() {
  const [searchParams, setSearchParams] = useSearchParams();
  // Below `xl` the open panel pushes every idea off a phone screen, so it starts
  // closed there unless the link already carries a filter.
  const [showFilters, setShowFilters] = useState(
    () =>
      window.innerWidth >= FILTERS_BESIDE_RESULTS_PX ||
      FILTER_PARAMS.some((param) => searchParams.has(param)),
  );
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const exportMenuRef = useRef<HTMLDivElement>(null);

  const limit = 20;
  const activeSearch = searchParams.get("search")?.trim() || "";
  const selectedSentiment = searchParams.get("sentiment") || "";
  const selectedDomain = searchParams.get("domain") || "";
  const minQuality = parseBoundedNumber(
    searchParams.get("min_quality"),
    0,
    1,
    0,
  );
  const sortByRaw = searchParams.get("sort_by");
  const sortOrderRaw = searchParams.get("order");
  const sortBy: SortBy =
    sortByRaw === "date" || sortByRaw === "sentiment" || sortByRaw === "quality"
      ? sortByRaw
      : "quality";
  const sortOrder: SortOrder =
    sortOrderRaw === "asc" || sortOrderRaw === "desc" ? sortOrderRaw : "desc";
  const offset = parseNonNegativeInt(searchParams.get("offset"));

  const [searchQuery, setSearchQuery] = useState(activeSearch);
  const debouncedSearch = useDebounce(searchQuery, 350);

  const updateParam = useCallback(
    (
      key: string,
      value: string | undefined,
      options: { resetOffset?: boolean } = {},
    ) => {
      const { resetOffset = true } = options;
      const next = new URLSearchParams(searchParams);
      if (value?.trim()) {
        next.set(key, value.trim());
      } else {
        next.delete(key);
      }
      if (resetOffset) {
        next.set("offset", "0");
      }
      setSearchParams(next);
    },
    [searchParams, setSearchParams],
  );

  const clearAllFilters = () => {
    setSearchParams({});
    setSearchQuery("");
  };

  // The URL search this input last matched. When the URL changes on its own
  // (Back, a link), the input follows it instead of writing the old term back.
  const syncedSearch = useRef(activeSearch);

  useEffect(() => {
    if (syncedSearch.current !== activeSearch) {
      syncedSearch.current = activeSearch;
      setSearchQuery(activeSearch);
      return;
    }
    if (debouncedSearch !== searchQuery) return;
    if (debouncedSearch.trim() === activeSearch) return;
    syncedSearch.current = debouncedSearch.trim();
    updateParam("search", debouncedSearch || undefined);
  }, [debouncedSearch, searchQuery, activeSearch, updateParam]);

  useEffect(() => {
    const handleOutsideClick = (event: MouseEvent) => {
      if (!exportMenuRef.current?.contains(event.target as Node)) {
        setExportMenuOpen(false);
      }
    };

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setExportMenuOpen(false);
      }
    };

    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  const {
    data: ideasResponse,
    isLoading,
    isFetching,
    isPlaceholderData,
    error,
    refetch,
  } = useQuery({
    queryKey: [
      "ideas",
      activeSearch,
      selectedSentiment,
      selectedDomain,
      minQuality,
      sortBy,
      sortOrder,
      offset,
      limit,
    ],
    queryFn: async () => {
      const params: IdeaQueryParams = {
        limit,
        offset,
        sort_by: sortBy,
        order: sortOrder,
      };
      if (activeSearch) params.q = activeSearch;
      if (selectedSentiment) params.sentiment = selectedSentiment;
      if (selectedDomain) params.domain = selectedDomain;
      if (minQuality > 0) params.min_quality = minQuality;

      return await api.getIdeas(params);
    },
    placeholderData: keepPreviousData,
    staleTime: 60000,
  });

  const ideas = useMemo(() => ideasResponse?.ideas ?? [], [ideasResponse]);
  const totalIdeas = ideasResponse?.pagination?.total ?? 0;
  const hasPrevPage = offset > 0;
  const hasNextPage = Boolean(ideasResponse?.pagination?.has_more);
  const startItem = ideas.length ? offset + 1 : 0;
  const endItem = offset + ideas.length;

  const hasActiveFilters =
    !!activeSearch ||
    !!selectedSentiment ||
    !!selectedDomain ||
    minQuality > 0 ||
    sortBy !== "quality" ||
    sortOrder !== "desc";
  const showInitialLoading = isLoading && !ideasResponse;
  const showUpdating = isFetching && !showInitialLoading;

  const handleExport = (format: "json" | "csv") => {
    if (!ideas.length) return;
    setExportMenuOpen(false);

    if (format === "json") {
      const blob = new Blob([JSON.stringify(ideas, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ideas-page-${Math.floor(offset / limit) + 1}-${new Date().toISOString().split("T")[0]}.json`;
      a.click();
      URL.revokeObjectURL(url);
      return;
    }

    const headers = [
      "Problem Statement",
      "Sentiment",
      "Quality Score",
      "Domain",
      "Date",
    ];
    const rows = ideas.map((idea: Idea) => [
      idea.problem_statement || "",
      idea.sentiment || "",
      idea.quality_score || 0,
      idea.domain || "",
      new Date(idea.extracted_at).toLocaleDateString(),
    ]);

    const csv = [
      headers.map(toCsvCell).join(","),
      ...rows.map((row: (string | number)[]) => row.map(toCsvCell).join(",")),
    ].join("\n");

    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `ideas-page-${Math.floor(offset / limit) + 1}-${new Date().toISOString().split("T")[0]}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="app-page min-h-screen">
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <p className="section-kicker">Ideas</p>
          <h1 className="mt-1 text-2xl sm:text-3xl font-bold">Ideas Browser</h1>
          <p className="mt-1 text-muted-foreground">
            Explore extracted app ideas with server-side search and filters
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            onClick={() => setShowFilters((prev) => !prev)}
            aria-expanded={showFilters}
          >
            <Filter className="mr-2 h-4 w-4" />
            {showFilters ? "Hide" : "Show"} Filters
          </Button>

          <div ref={exportMenuRef} className="relative">
            <Button
              type="button"
              variant="outline"
              onClick={() => setExportMenuOpen((open) => !open)}
              aria-expanded={exportMenuOpen}
              aria-controls="ideas-export-menu"
              aria-haspopup="true"
            >
              <Download className="mr-2 h-4 w-4" />
              Export
            </Button>
            <div
              id="ideas-export-menu"
              aria-label="Export format options"
              aria-hidden={!exportMenuOpen}
              className={`absolute right-0 z-20 mt-2 w-40 rounded-md border bg-popover text-popover-foreground shadow-md transition-opacity duration-150 ${
                exportMenuOpen
                  ? "visible opacity-100"
                  : "invisible opacity-0 pointer-events-none"
              }`}
            >
              <button
                type="button"
                onClick={() => handleExport("json")}
                aria-label="Export page as JSON"
                className="focus-ring w-full rounded-t-xl px-4 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground transition-colors"
              >
                Export Page (JSON)
              </button>
              <button
                type="button"
                onClick={() => handleExport("csv")}
                aria-label="Export page as CSV"
                className="focus-ring w-full rounded-b-xl px-4 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground transition-colors"
              >
                Export Page (CSV)
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-6 xl:flex-row xl:items-start">
        {showFilters && (
          <motion.aside
            initial={{ opacity: 0, x: -20 }}
            animate={{ opacity: 1, x: 0 }}
            className="w-full xl:w-72 xl:sticky xl:top-4"
          >
            <div className="card p-6 space-y-6">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold">Filters</h2>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-auto p-0"
                  onClick={clearAllFilters}
                >
                  Clear
                </Button>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="search-input"
                  className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
                >
                  Search
                </label>
                <div className="relative">
                  <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                  <input
                    id="search-input"
                    type="search"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search ideas…"
                    className="field-control h-9 pl-9 pr-10"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => {
                        setSearchQuery("");
                        updateParam("search", undefined);
                      }}
                      className="focus-ring absolute right-2 top-1.5 rounded-lg p-1 text-muted-foreground hover:text-foreground"
                      aria-label="Clear search"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="sentiment-select"
                  className="text-sm font-medium leading-none"
                >
                  Sentiment
                </label>
                <select
                  id="sentiment-select"
                  value={selectedSentiment}
                  onChange={(e) =>
                    updateParam("sentiment", e.target.value || undefined)
                  }
                  onBlur={(e) =>
                    updateParam("sentiment", e.target.value || undefined)
                  }
                  className="field-control h-9"
                >
                  <option value="">All Sentiments</option>
                  {sentimentOptions.map((sentiment) => (
                    <option key={sentiment} value={sentiment}>
                      {sentiment.charAt(0).toUpperCase() + sentiment.slice(1)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="domain-select"
                  className="text-sm font-medium leading-none"
                >
                  Domain
                </label>
                <select
                  id="domain-select"
                  value={selectedDomain}
                  onChange={(e) =>
                    updateParam("domain", e.target.value || undefined)
                  }
                  onBlur={(e) =>
                    updateParam("domain", e.target.value || undefined)
                  }
                  className="field-control h-9"
                >
                  <option value="">All Domains</option>
                  {domainOptions.map((domain) => (
                    <option key={domain} value={domain}>
                      {domain.charAt(0).toUpperCase() + domain.slice(1)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-2">
                <div className="flex justify-between">
                  <label
                    htmlFor="quality-range"
                    className="text-sm font-medium leading-none"
                  >
                    Min Quality
                  </label>
                  <span className="text-xs text-muted-foreground">
                    {minQuality.toFixed(1)}
                  </span>
                </div>
                <input
                  id="quality-range"
                  type="range"
                  min="0"
                  max="1"
                  step="0.1"
                  value={minQuality}
                  onChange={(e) => {
                    const value = Number.parseFloat(e.target.value);
                    updateParam(
                      "min_quality",
                      value > 0 ? value.toString() : undefined,
                    );
                  }}
                  className="w-full h-2 bg-secondary rounded-lg appearance-none cursor-pointer"
                />
                <div className="flex justify-between text-xs text-muted-foreground">
                  <span>0.0</span>
                  <span>1.0</span>
                </div>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="sort-select"
                  className="text-sm font-medium leading-none"
                >
                  Sort By
                </label>
                <select
                  id="sort-select"
                  value={sortBy}
                  onChange={(e) => updateParam("sort_by", e.target.value)}
                  onBlur={(e) => updateParam("sort_by", e.target.value)}
                  className="field-control h-9"
                >
                  <option value="quality">Quality Score</option>
                  <option value="date">Date (Newest by default)</option>
                  <option value="sentiment">Sentiment Score</option>
                </select>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="order-select"
                  className="text-sm font-medium leading-none"
                >
                  Sort Order
                </label>
                <select
                  id="order-select"
                  value={sortOrder}
                  onChange={(e) =>
                    updateParam("order", e.target.value as SortOrder)
                  }
                  onBlur={(e) =>
                    updateParam("order", e.target.value as SortOrder)
                  }
                  className="field-control h-9"
                >
                  <option value="desc">Descending</option>
                  <option value="asc">Ascending</option>
                </select>
              </div>
            </div>
          </motion.aside>
        )}

        <div className="flex-1 space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground mb-4">
            <div className="flex items-center gap-1.5 rounded-xl border border-border/70 bg-card px-2.5 py-1 shadow-sm">
              <Sparkles className="w-3.5 h-3.5 text-primary" />
              <span className="font-medium text-foreground">
                {startItem}-{endItem}
              </span>
              <span>of {totalIdeas} ideas</span>
            </div>
            {hasActiveFilters && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 px-2 text-xs"
                onClick={clearAllFilters}
              >
                <X className="mr-1 h-3 w-3" />
                Clear Filters
              </Button>
            )}
          </div>

          {showUpdating && (
            <output
              data-testid="ideas-updating-indicator"
              className="inline-flex items-center rounded-xl border border-border/70 bg-card px-3 py-1 text-xs font-medium text-muted-foreground"
              aria-live="polite"
            >
              Updating results…
            </output>
          )}

          <IdeasResultsView
            showInitialLoading={showInitialLoading}
            error={error}
            ideas={ideas}
            totalIdeas={totalIdeas}
            offset={offset}
            limit={limit}
            hasPrevPage={hasPrevPage}
            hasNextPage={hasNextPage}
            isPlaceholderData={isPlaceholderData}
            isFetching={isFetching}
            clearAllFilters={clearAllFilters}
            updateParam={updateParam}
            onRetry={refetch}
          />
        </div>
      </div>
    </div>
  );
}
