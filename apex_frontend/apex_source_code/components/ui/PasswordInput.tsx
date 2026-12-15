"use client";

import { useRef, useState } from "react";

interface PasswordInputProps {
    onChange: (value: string) => void;
    label?: string;
    placeholder?: string;
    disabled?: boolean;
    required?: boolean;
    id?: string;
}

export default function PasswordInput({
    onChange,
    label = "Password",
    placeholder = "Enter your password",
    disabled = false,
    required = true,
    id = "password",
}: PasswordInputProps) {
    const [showPassword, setShowPassword] = useState(false);
    const inputRef = useRef<HTMLInputElement>(null);
    const handleChange = () => {
        const val = inputRef.current?.value || "";
        onChange(val.replace(/\s/g, ""));
    };
    const inputClass =
        "h-12 px-3 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500";


    return (
        <div className="space-y-1 relative">
            <label
                style={{ color: "#2B3674" }}
                htmlFor={id}
                className="block text-gray-700 text-base font-semibold mb-2"
            >
                {label} <span className="text-red-600">*</span>
            </label>
            <input
                ref={inputRef}
                id={id}
                type={showPassword ? "text" : "password"}
                onChange={handleChange}
                placeholder={placeholder}
                required={required}
                disabled={disabled}
                className="w-full p-2 border border-gray-300 rounded-2xl focus:outline-none focus:ring-2 focus:ring-blue-500"
                autoComplete="current-password"
            />
            <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute right-3 top-[38px] text-gray-500 hover:text-gray-700 font-500"
                tabIndex={-1}
                aria-label={showPassword ? "Hide password" : "Show password"}
                role="button"
            >
                {showPassword ? <span>Hide </span> : <span>Show</span>}
            </button>
        </div>
    );
}