"use client";

type NSELoaderProps = {
  label?: string;
  compact?: boolean;
};

export function NSELoader({ label = "Loading marketplace...", compact = false }: NSELoaderProps) {
  return (
    <div 
      className={`flex items-center justify-center ${compact ? "py-6" : "py-12"}`} 
      role="status" 
      aria-live="polite"
    >
      <div className="text-center">
        <div className="inline-block">
          <div className="relative w-8 h-8">
            <div className="absolute inset-0 bg-gradient-to-r from-blue-500 to-purple-600 rounded-full animate-spin" 
                 style={{ animation: "spin 3s linear infinite" }}>
            </div>
            <div className="absolute inset-1 bg-white dark:bg-slate-900 rounded-full" />
          </div>
        </div>
        {label && <p className="text-muted-foreground mt-4 text-sm">{label}</p>}
      </div>
    </div>
  );
}
