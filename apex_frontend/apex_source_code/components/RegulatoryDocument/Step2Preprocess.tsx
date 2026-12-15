"use client";
import { useEffect, useState } from "react";
import { Progress } from "@/components/ui/progress";

interface Step2PreprocessProps {
  onNext: () => void;
}

export function Step2Preprocess({ onNext }: Step2PreprocessProps) {
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    const interval = setInterval(() => {
      setProgress((prev) => {
        if (prev >= 100) {
          clearInterval(interval);
          setTimeout(() => onNext(), 1000);
          return 100;
        }
        return prev + 2;
      });
    }, 100);

    return () => clearInterval(interval);
  }, [onNext]);

  return (
    <div className="flex flex-col items-center justify-center min-h-[60vh]">
      <div className="w-full max-w-2xl">
        {/* Document Preview */}
        <div className="bg-card border border-border rounded-lg p-8 mb-8 shadow-lg">
          <div className="space-y-2">
            {Array.from({ length: 15 }).map((_, i) => (
              <div
                key={i}
                className="h-4 bg-muted rounded animate-pulse"
                style={{
                  width: `${Math.random() * 40 + 60}%`,
                  animationDelay: `${i * 0.1}s`,
                }}
              />
            ))}
          </div>
        </div>

        {/* Progress Bar */}
        <div className="space-y-4">
          <Progress value={progress} className="h-2" />
          <div className="flex items-center justify-center">
            <h2 className="text-2xl font-bold text-primary">
              Preprocessing Document...
            </h2>
          </div>
        </div>

        {/* Signature */}
        <div className="mt-8 flex justify-center">
          <div className="text-6xl font-serif text-foreground opacity-20">
            Signature
          </div>
        </div>
      </div>
    </div>
  );
}

