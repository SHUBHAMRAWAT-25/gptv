"use client";



import { useState, useEffect, useMemo } from "react";

import {

 Dialog,

 DialogContent,

 DialogHeader,

 DialogTitle,

 DialogFooter,

} from "@/components/ui/dialog";

import {

 Select,

 SelectContent,

 SelectItem,

 SelectTrigger,

 SelectValue,

} from "@/components/ui/select";

import { Button } from "@/components/ui/button";

import { Label } from "@/components/ui/label";

import { Checkbox } from "@/components/ui/checkbox";

import { SummaryConfig, formatSummaryHint, isMultiSelectField, FieldConfig } from "@/lib/chat/command-parser";



interface SummaryDialogProps {

 open: boolean;

 onOpenChange: (open: boolean) => void;

 config: SummaryConfig; // Required - no fallback to hardcoded config

 onGenerate: (hint: string) => void;

}



export function SummaryDialog({

 open,

 onOpenChange,

 config,

 onGenerate,

}: SummaryDialogProps) {

 // Use provided config only (no fallback)

 const dialogConfig = config;

 

 // Extract field configs (exclude CONTROL_KEY and other non-field properties)

 const fieldConfigs = useMemo(() => {

  const fields: Record<string, FieldConfig> = {};

  // If config is empty or invalid, return empty fields (dialog won't show anything useful)

  if (!dialogConfig || typeof dialogConfig !== 'object') {

   return fields;

  }

  for (const [key, value] of Object.entries(dialogConfig)) {

   // Skip CONTROL_KEY and any string values (non-field configs)

   if (key !== 'CONTROL_KEY' && typeof value === 'object' && value !== null && 'label' in value && 'options' in value) {

    fields[key] = value as FieldConfig;

   }

  }

  return fields;

 }, [dialogConfig]);



 // Initialize state dynamically based on field configs

 const [selections, setSelections] = useState<Record<string, string | string[]>>(() => {

  const initial: Record<string, string | string[]> = {};

  for (const [key, fieldConfig] of Object.entries(fieldConfigs)) {

   if (isMultiSelectField(key)) {

    // For multi-select, start with empty array

    initial[key] = [];

   } else {

    // For single select, use first option as default

    initial[key] = fieldConfig.options[0] || '';

   }

  }

  return initial;

 });



 // Reset to defaults when dialog opens or config changes

 useEffect(() => {

  if (open) {

   const reset: Record<string, string | string[]> = {};

   for (const [key, fieldConfig] of Object.entries(fieldConfigs)) {

    if (isMultiSelectField(key)) {

     reset[key] = [];

    } else {

     reset[key] = fieldConfig.options[0] || '';

    }

   }

   setSelections(reset);

  }

 }, [open, fieldConfigs]);



 // Handle single select change

 const handleSingleSelectChange = (fieldKey: string, value: string) => {

  setSelections((prev) => ({

   ...prev,

   [fieldKey]: value,

  }));

 };



 // Handle multi-select toggle

 const handleMultiSelectToggle = (fieldKey: string, option: string) => {

  setSelections((prev) => {

   const currentValues = (prev[fieldKey] as string[]) || [];

   if (currentValues.includes(option)) {

    return {

     ...prev,

     [fieldKey]: currentValues.filter((item) => item !== option),

    };

   } else {

    return {

     ...prev,

     [fieldKey]: [...currentValues, option],

    };

   }

  });

 };



 const handleGenerate = () => {

  // Build selections object with CONTROL_KEY if present

  const selectionsWithControlKey: Record<string, string | string[]> = {

   ...selections,

  };

  

  // Add CONTROL_KEY if it exists in config

  if (typeof dialogConfig.CONTROL_KEY === 'string') {

   selectionsWithControlKey.CONTROL_KEY = dialogConfig.CONTROL_KEY;

  }



  const hint = formatSummaryHint(selectionsWithControlKey);



  if (hint) {

   onGenerate(hint);

   onOpenChange(false);

   

   // Reset selections

   const reset: Record<string, string | string[]> = {};

   for (const [key, fieldConfig] of Object.entries(fieldConfigs)) {

    if (isMultiSelectField(key)) {

     reset[key] = [];

    } else {

     reset[key] = fieldConfig.options[0] || '';

    }

   }

   setSelections(reset);

  }

 };



 // Validate form dynamically

 const isFormValid = useMemo(() => {

  for (const [key, fieldConfig] of Object.entries(fieldConfigs)) {

   const value = selections[key];

   if (isMultiSelectField(key)) {

    // Multi-select must have at least one selection

    if (!Array.isArray(value) || value.length === 0) {

     return false;

    }

   } else {

    // Single select must have a value

    if (!value || value === '') {

     return false;

    }

   }

  }

  return true;

 }, [selections, fieldConfigs]);



 // Convert field configs to array for rendering

 const fieldEntries = Object.entries(fieldConfigs);



 return (

  <Dialog open={open} onOpenChange={onOpenChange}>

   <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">

    <DialogHeader>

     <DialogTitle>Summarise the Document</DialogTitle>

    </DialogHeader>



    <div className="grid grid-cols-1 md:grid-cols-2 gap-6 py-4">

     {fieldEntries.map(([fieldKey, fieldConfig]) => {

      const isMultiSelect = isMultiSelectField(fieldKey);

      const currentValue = selections[fieldKey];



      return (

       <div key={fieldKey} className="space-y-2">

        <Label htmlFor={fieldKey} className="text-sm font-semibold text-foreground">

         {fieldConfig.label}

        </Label>

        

        {isMultiSelect ? (

         // Multi-select with checkboxes

         <div className="space-y-2 border border-border rounded-md p-3 max-h-48 overflow-y-auto">

          {fieldConfig.options.map((option) => {

           const checked = Array.isArray(currentValue) && currentValue.includes(option);

           return (

            <div key={option} className="flex items-center space-x-2">

             <Checkbox

              id={`${fieldKey}-${option}`}

              checked={checked}

              onCheckedChange={() => handleMultiSelectToggle(fieldKey, option)}

             />

             <Label

              htmlFor={`${fieldKey}-${option}`}

              className="text-sm font-normal cursor-pointer flex-1"

             >

              {option}

             </Label>

            </div>

           );

          })}

         </div>

        ) : (

         // Single select dropdown

         <Select

          value={typeof currentValue === 'string' ? currentValue : ''}

          onValueChange={(value) => handleSingleSelectChange(fieldKey, value)}

         >

          <SelectTrigger id={fieldKey}>

           <SelectValue placeholder={`Select ${fieldConfig.label.toLowerCase()}`} />

          </SelectTrigger>

          <SelectContent>

           {fieldConfig.options.map((option) => (

            <SelectItem key={option} value={option}>

             {option}

            </SelectItem>

           ))}

          </SelectContent>

         </Select>

        )}

       </div>

      );

     })}

    </div>



    <DialogFooter>

     <Button

      variant="outline"

      onClick={() => onOpenChange(false)}

      className="w-full sm:w-auto"

     >

      Cancel

     </Button>

     <Button

      onClick={handleGenerate}

      disabled={!isFormValid}

      className="w-full sm:w-auto"

     >

      Generate Summary

     </Button>

    </DialogFooter>

   </DialogContent>

  </Dialog>

 );

}

