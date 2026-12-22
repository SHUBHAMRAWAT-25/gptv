"use client";

import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

interface ProgressStepperProps {
  currentStep: number;
  steps: any[];
}

export function ProgressStepper({ currentStep, steps }: ProgressStepperProps) {
  return (
    <div className="flex items-center justify-between w-full max-w-4xl mx-auto py-4 sm:py-6 px-1 min-w-0 overflow-x-auto">
      {steps.map((step, index) => {
        const isCompleted = step.id < currentStep;
        const isActive = step.id === currentStep;
        const isPending = step.id > currentStep;

        return (
          <div key={step.id} className="flex items-center flex-1 min-w-0">
            {/* Step Circle */}
            <div className="flex flex-col items-center min-w-0 px-0.5">
              <div
                className={cn(
                  "w-8 h-8 sm:w-12 sm:h-12 rounded-full flex items-center justify-center font-semibold text-sm sm:text-base transition-all shadow-md shrink-0",
                  isCompleted &&
                    "bg-green-500 text-white border-2 border-green-500",
                  isActive &&
                    "bg-primary text-primary-foreground border-2 border-primary shadow-lg scale-110",
                  isPending &&
                    "bg-muted text-muted-foreground border-2 border-muted"
                )}
              >
                {isCompleted ? (
                  <Check className="h-5 w-5" />
                ) : (
                  <span>{step.id}</span>
                )}
              </div>
              <span
                className={cn(
                  "mt-2 sm:mt-3 text-[10px] sm:text-sm font-semibold text-center leading-tight max-w-[4.5rem] sm:max-w-[7rem] lg:max-w-none break-words",
                  isActive && "text-primary font-bold",
                  isPending && "text-muted-foreground",
                  isCompleted && "text-green-600"
                )}
              >
                {step.label}
              </span>
            </div>

            {/* Connector Line */}
            {index < steps.length - 1 && (
              <div
                className={cn(
                  "flex-1 h-1 mx-1 sm:mx-4 lg:mx-6 transition-all rounded-full min-w-[8px]",
                  isCompleted ? "bg-green-500" : "bg-muted"
                )}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
