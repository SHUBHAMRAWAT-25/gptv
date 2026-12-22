"use client";

import { useState, Dispatch, SetStateAction } from "react";

interface ChatCheckboxProps {
  label?: string;
  className?: string;
  isChecked?: boolean;
  onChange?: (checked: boolean) => void;
}

export function ChatCheckbox({
  label = "Enable feature",
  className = "",
  isChecked: isCheckedProp,
  onChange
}: ChatCheckboxProps) {
  const [internalChecked, setInternalChecked] = useState<boolean>(false);

  const isControlled = isCheckedProp !== undefined;
  const effectiveChecked = isControlled ? !!isCheckedProp : internalChecked;

  const handleCheckboxChange = () => {
    const newValue = !effectiveChecked;
    if (isControlled) {
      onChange?.(newValue);
    } else {
      setInternalChecked(newValue);
    }
    console.log(`Checkbox ${effectiveChecked ? 'unchecked' : 'checked'}`);
  };

  return (
    <div className={`flex items-center gap-2 ${className}`}>
      <input
        type="checkbox"
        id="chat-checkbox"
        checked={effectiveChecked}
        onChange={handleCheckboxChange}
        className="h-4 w-4 rounded border-border text-primary focus:ring-primary sr-only"
      />
      <label
        htmlFor="chat-checkbox"
        className="text-sm font-medium text-foreground cursor-pointer"
      >
        {label}
      </label>
    </div>
  );
}