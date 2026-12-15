"use client";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";

interface Step3SelectTemplateProps {
  templateData: any;
  onTemplateChange: (data: any) => void;
  onNext: () => void;
}

export function Step3SelectTemplate({
  templateData,
  onTemplateChange,
  onNext,
}: Step3SelectTemplateProps) {
  const [formData, setFormData] = useState({
    summaryType: "",
    summaryStyle: "",
    summaryFocus: "",
    summaryTone: "",
    template: "",
  });

  const handleChange = (field: string, value: string) => {
    const newData = { ...formData, [field]: value };
    setFormData(newData);
    onTemplateChange(newData);
  };

  const handleConfirm = () => {
    if (
      formData.summaryType &&
      formData.summaryStyle &&
      formData.summaryFocus &&
      formData.summaryTone &&
      formData.template
    ) {
      onNext();
    }
  };

  return (
    <div className="max-w-4xl mx-auto">
      <div className="mb-6">
        <h1 className="text-3xl font-bold mb-2">Select Template</h1>
        <p className="text-muted-foreground">Loream Ipsum</p>
      </div>

      <Card>
        <CardContent className="p-8">
          <div className="grid grid-cols-2 gap-6">
            {/* Summary Type */}
            <div className="space-y-2">
              <Label htmlFor="summary-type">Select Summary Type</Label>
              <Select
                value={formData.summaryType}
                onValueChange={(value) => handleChange("summaryType", value)}
              >
                {/* <SelectTrigger id="summary-type">
                  <SelectValue placeholder="Select Summary Type" />
                </SelectTrigger> */}
                <SelectContent>
                  <SelectItem value="executive">Executive Summary</SelectItem>
                  <SelectItem value="detailed">Detailed Summary</SelectItem>
                  <SelectItem value="brief">Brief Summary</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* Summary Style */}
            <div className="space-y-2">
              <Label htmlFor="summary-style">Select Summary Style</Label>
              <Select
                value={formData.summaryStyle}
                onValueChange={(value) => handleChange("summaryStyle", value)}
              >
                {/* <SelectTrigger id="summary-style">
                  <SelectValue placeholder="Select Summary Style" />
                </SelectTrigger> */}
                <SelectContent>
                  <SelectItem value="email">Email address</SelectItem>
                  <SelectItem value="formal">Formal</SelectItem>
                  <SelectItem value="casual">Casual</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* Summary Focus */}
            <div className="space-y-2">
              <Label htmlFor="summary-focus">Select Summary Focus</Label>
              <Select
                value={formData.summaryFocus}
                onValueChange={(value) => handleChange("summaryFocus", value)}
              >
                {/* <SelectTrigger id="summary-focus">
                  <SelectValue placeholder="Select Summary Focus" />
                </SelectTrigger> */}
                <SelectContent>
                  <SelectItem value="key-points">Key Points</SelectItem>
                  <SelectItem value="overview">Overview</SelectItem>
                  <SelectItem value="analysis">Analysis</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* Summary Tone */}
            <div className="space-y-2">
              <Label htmlFor="summary-tone">Select Summary Tone</Label>
              <Select
                value={formData.summaryTone}
                onValueChange={(value) => handleChange("summaryTone", value)}
              >
                {/* <SelectTrigger id="summary-tone">
                  <SelectValue placeholder="Select Summary Tone" />
                </SelectTrigger> */}
                <SelectContent>
                  <SelectItem value="professional">Professional</SelectItem>
                  <SelectItem value="friendly">Friendly</SelectItem>
                  <SelectItem value="neutral">Neutral</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* Template */}
            <div className="space-y-2 col-span-2">
              <Label htmlFor="template">Select Template</Label>
              <Select
                value={formData.template}
                onValueChange={(value) => handleChange("template", value)}
              >
                <SelectTrigger id="template">
                  <SelectValue placeholder="Select Template" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="template1">Template 1</SelectItem>
                  <SelectItem value="template2">Template 2</SelectItem>
                  <SelectItem value="template3">Template 3</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="flex justify-end mt-8">
            <Button onClick={handleConfirm} className="px-8">
              Confirm Template
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

