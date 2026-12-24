import { useEffect } from "react";
import { useLocation } from "react-router-dom";

const SITE_ORIGIN = "https://app-idea-miner.elizabethannstein.com";

interface RouteMeta {
  title: string;
  description: string;
}

const HOME: RouteMeta = {
  title: "App-Idea Miner - Discover Validated Opportunities",
  description:
    'Discover validated app opportunities from real user needs. App-Idea Miner collects and clusters "I wish there was an app" posts into evidence-backed opportunities.',
};

const ROUTES: Record<string, RouteMeta> = {
  "/clusters": {
    title: "Explore Clusters - App-Idea Miner",
    description: "Browse app opportunity clusters built from real user posts, with filters and search.",
  },
  "/ideas": {
    title: "Ideas Browser - App-Idea Miner",
    description: "Search and filter individual app ideas extracted from real user posts.",
  },
  "/opportunities": {
    title: "Opportunity Scores - App-Idea Miner",
    description: "Market validation scores for each app opportunity cluster, ranked.",
  },
  "/analytics": {
    title: "Analytics - App-Idea Miner",
    description: "Trends across the app opportunities collected by App-Idea Miner.",
  },
  "/forgot-password": {
    title: "Forgot Password - App-Idea Miner",
    description: "Request a link to reset your App-Idea Miner password.",
  },
  "/reset-password": {
    title: "Reset Password - App-Idea Miner",
    description: "Choose a new password for your App-Idea Miner account.",
  },
};

function setContent(selector: string, content: string): void {
  document.head.querySelector<HTMLMetaElement>(selector)?.setAttribute("content", content);
}

/**
 * Gives each route its own title, description and canonical URL. index.html
 * has no canonical: one fixed tag would mark every route as a copy of the home page.
 */
export function useRouteMeta(): void {
  const { pathname } = useLocation();

  useEffect(() => {
    const path = pathname.replace(/\/+$/, "") || "/";
    const { title, description } = ROUTES[path] ?? HOME;
    const url = `${SITE_ORIGIN}${path}`;

    document.title = title;
    setContent('meta[name="description"]', description);
    setContent('meta[property="og:title"]', title);
    setContent('meta[property="og:description"]', description);
    setContent('meta[property="og:url"]', url);

    let canonical = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]');
    if (!canonical) {
      canonical = document.createElement("link");
      canonical.rel = "canonical";
      document.head.appendChild(canonical);
    }
    canonical.href = url;
  }, [pathname]);
}
