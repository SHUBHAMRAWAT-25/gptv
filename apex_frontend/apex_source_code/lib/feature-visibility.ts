/**
 * Feature visibility utilities for dynamic menu access control.
 *
 * This module provides functions to determine which features are visible
 * to the current user based on their AUM_FEATURE_OPTIONS from the IDAM service.
 */

import { UNIVERSAL_FEATURE_IDS } from "./idam-feature-access";

export interface FeatureConfig {
  id: string;
  name: string;
  title: string;
  description: string;
  icon: any;
  variant: string;
  path: string;
  disabled?: boolean;
}

/**
 * Fetch user's accessible features from the IDAM service.
 */
export async function fetchUserFeatures(): Promise<FeatureConfig[]> {
  try {
    const response = await fetch(`/api/user/features`, {
      method: "GET",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      cache: "no-store",
    });

    if (!response.ok) {
      console.error("Failed to fetch user features:", response.status);
      return [];
    }

    const json = await response.json();

    if (json.success && json.data?.features) {
      return json.data.features;
    }

    return [];
  } catch (error) {
    console.error("Error fetching user features:", error);
    return [];
  }
}

/**
 * Check if a feature is accessible to the user.
 *
 * @param featureId - The feature ID to check
 * @param userFeatures - Array of features accessible to the user
 * @returns True if the feature is accessible, false otherwise
 */
export function isFeatureAccessible(
  featureId: string,
  userFeatures: FeatureConfig[]
): boolean {
  // Universal features are always accessible
  if (UNIVERSAL_FEATURE_IDS.has(featureId)) {
    return true;
  }

  // Check if feature is in user's accessible features
  return userFeatures.some(feature => feature.id === featureId);
}

/**
 * Filter features based on user access.
 *
 * @param allFeatures - All available features
 * @param userFeatures - Features accessible to the user
 * @returns Filtered array of accessible features
 */
export function filterAccessibleFeatures(
  allFeatures: FeatureConfig[],
  userFeatures: FeatureConfig[]
): FeatureConfig[] {
  return allFeatures.map(feature => ({
    ...feature,
    disabled: !isFeatureAccessible(feature.id, userFeatures)
  })).filter(feature => !feature.disabled);
}

/**
 * Get feature by ID from an array of features.
 *
 * @param features - Array of features
 * @param featureId - The ID of the feature to find
 * @returns The feature if found, undefined otherwise
 */
export function getFeatureById(
  features: FeatureConfig[],
  featureId: string
): FeatureConfig | undefined {
  return features.find(feature => feature.id === featureId);
}