/**
 * Generates a time-based greeting based on the current time
 * @returns {string} A greeting like "Good morning", "Good afternoon", or "Good evening"
 */
export function getTimeBasedGreeting(): string {
  const now = new Date();
  const hours = now.getHours();

  // Time ranges based on user's local time
  // Morning: 5:00 AM - 11:59 AM
  // Afternoon: 12:00 PM - 4:59 PM
  // Evening: 5:00 PM - 4:59 AM

  if (hours >= 5 && hours < 12) {
    return "Good morning";
  } else if (hours >= 12 && hours < 17) {
    return "Good afternoon";
  } else {
    return "Good evening";
  }
}

/**
 * Generates a personalized greeting with time-based salutation
 * @param name - User's name
 * @returns {string} Formatted greeting like "Good morning, John"
 */
export function getPersonalizedGreeting(name: string): string {
  const timeBasedGreeting = getTimeBasedGreeting();
  return `${timeBasedGreeting}, ${name}`;
}