import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * Convert Unix timestamp (epoch time in milliseconds) to readable date/time string
 * @param timestamp - Unix timestamp in milliseconds (or seconds, will be auto-detected)
 * @returns Formatted date/time string (e.g., "11/01/2025 11:00 am")
 */
export function formatTimestamp(timestamp: number | null | undefined): string {
  if (!timestamp) {
    return "";
  }
  
  // Handle both seconds and milliseconds timestamps
  // If timestamp is less than 1e12, assume it's in seconds, otherwise milliseconds
  const date = new Date(timestamp < 1e12 ? timestamp * 1000 : timestamp);
  
  // Check if date is valid
  if (isNaN(date.getTime())) {
    return "";
  }
  
  // Format: MM/DD/YYYY HH:MM am/pm
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const year = date.getFullYear();
  
  let hours = date.getHours();
  const minutes = String(date.getMinutes()).padStart(2, "0");
  const ampm = hours >= 12 ? "pm" : "am";
  hours = hours % 12;
  hours = hours ? hours : 12; // the hour '0' should be '12'
  const formattedHours = String(hours).padStart(2, "0");
  
  return `${month}/${day}/${year} ${formattedHours}:${minutes} ${ampm}`;
}

/**
 * Convert Unix timestamp to a relative time string (e.g., "2 hours ago", "Yesterday")
 * @param timestamp - Unix timestamp in milliseconds (or seconds, will be auto-detected)
 * @returns Relative time string or formatted date if more than 7 days ago
 */
export function formatRelativeTime(timestamp: number | null | undefined): string {
  if (!timestamp) {
    return "";
  }
  
  // Handle both seconds and milliseconds timestamps
  const date = new Date(timestamp < 1e12 ? timestamp * 1000 : timestamp);
  
  // Check if date is valid
  if (isNaN(date.getTime())) {
    return "";
  }
  
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSeconds = Math.floor(diffMs / 1000);
  const diffMinutes = Math.floor(diffSeconds / 60);
  const diffHours = Math.floor(diffMinutes / 60);
  const diffDays = Math.floor(diffHours / 24);
  
  if (diffSeconds < 60) {
    return "Just now";
  } else if (diffMinutes < 60) {
    return `${diffMinutes} ${diffMinutes === 1 ? "minute" : "minutes"} ago`;
  } else if (diffHours < 24) {
    return `${diffHours} ${diffHours === 1 ? "hour" : "hours"} ago`;
  } else if (diffDays === 1) {
    return "Yesterday";
  } else if (diffDays < 7) {
    return `${diffDays} days ago`;
  } else {
    // For older dates, return formatted date
    return formatTimestamp(timestamp);
  }
}

