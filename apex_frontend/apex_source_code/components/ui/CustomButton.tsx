import React from 'react';

type CustomButtonProps = {
  label: string;
  onClick: () => void;
  type?: 'button' | 'submit' | 'reset';
  disabled?: boolean;
  theme?: any;
  className?: string;
};

const CustomButton: React.FC<CustomButtonProps> = ({
  label,
  onClick,
  type = 'button',
  disabled = false,
  theme = 'primary',
  className = ''
}) => {
  const baseClasses = 'text-sm rounded px-4 py-2 focus:outline-none';
  const primaryClasses = 'border text-sm bg-custom-blue-500 text-white hover:bg-custom-blue-900 focus:outline-none disabled:bg-custom-blue-300';
  const secondaryClasses = 'bg-gray-500 text-sm text-white hover:bg-gray-600 disabled:bg-gray-300';
  const plainClasses = 'bg-white text-sm text-black hover:bg-gray-100 disabled:bg-gray-200';
  const classes = `${baseClasses} ${theme === 'primary' ? primaryClasses : theme === 'secondary' ? secondaryClasses : plainClasses} ${className}`;

  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={classes}
    >
      {label}
    </button>
  );
};

export default CustomButton;
