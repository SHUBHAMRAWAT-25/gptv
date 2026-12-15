"use client";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Download, CheckCircle2 } from "lucide-react";

export function Step5Export() {
  const handleDownload = () => {
    // Simulate PDF download

  };

  return (
    <div className="max-w-2xl mx-auto">
      <Card>
        <CardContent className="p-12 text-center">
          <div className="flex flex-col items-center gap-6">
            <div className="w-20 h-20 rounded-full bg-green-100 flex items-center justify-center">
              <CheckCircle2 className="h-12 w-12 text-green-600" />
            </div>
            <div>
              <h2 className="text-2xl font-bold mb-2">Export Complete!</h2>
              <p className="text-muted-foreground">
                Your document summary has been successfully exported as PDF.
              </p>
            </div>
            <Button onClick={handleDownload} size="lg" className="mt-4">
              <Download className="h-4 w-4 mr-2" />
              Download PDF
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

