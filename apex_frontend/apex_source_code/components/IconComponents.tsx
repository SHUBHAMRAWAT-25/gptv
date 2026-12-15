"use client";

export function ThumbIcon({ 
  down = false, 
  active = false,
  className = ""
}: { 
  down?: boolean; 
  active?: boolean;
  className?: string;
}) {
  return (
    <svg
      className={`w-5 h-5 ${className}`}
      viewBox="0 0 24 24"
      aria-hidden="true"
      style={down ? { transform: "rotate(180deg)" } : undefined}
    >
      {active ? (
        <path
          fill="currentColor"
          d="M2 10h4v12H2zM22 11.2c0-1.2-1-2.2-2.2-2.2h-6.1l.9-4.3c.1-.3 0-.7-.2-1L13.2 2 7.6 7.6C7.2 8 7 8.5 7 9.1V20c0 1.1.9 2 2 2h8.3c.8 0 1.6-.5 1.9-1.3l2.7-6.3c.1-.3.2-.6.2-.9v-2.3z"
        />
      ) : (
        <path
          fill="none"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinejoin="round"
          strokeLinecap="round"
          d="M2.5 10.5h3v11h-3zM21.5 11.2c0-.95-.75-1.7-1.7-1.7h-6.4l.95-4.4c.06-.29-.02-.58-.22-.78l-1.1-1.1-5.2 5.2c-.34.34-.53.8-.53 1.28V20c0 .83.67 1.5 1.5 1.5h8.56c.6 0 1.14-.36 1.38-.92l2.57-5.95c.12-.27.19-.57.19-.87z"
        />
      )}
    </svg>
  );
}

export function DownloadIcon({ className = "" }: { className?: string }) {
  return (
    <svg 
      className={`w-5 h-5 ${className}`}
      viewBox="0 0 24 24" 
      fill="none" 
      aria-hidden="true"
    >
      <path fill="currentColor" d="M9 2h6v10h5l-8 9-8-9h5z" />
      <rect x="2.5" y="20.2" width="19" height="2.8" fill="currentColor" />
    </svg>
  );
}

export function SearchIcon({ className = "" }: { className?: string }) {
  return (
    <svg
      className={`w-5 h-5 ${className}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="11" cy="11" r="8" />
      <path d="m21 21-4.35-4.35" />
    </svg>
  );
}

export function ShieldIcon({ className = "" }: { className?: string }) {
  return (
    <svg
      className={`w-5 h-5 ${className}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <circle cx="12" cy="12" r="2" />
    </svg>
  );
}
