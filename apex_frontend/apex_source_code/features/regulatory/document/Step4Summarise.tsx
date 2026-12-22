"use client";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Copy, ChevronLeft, ChevronRight, ZoomIn, ZoomOut, Download, MoreVertical } from "lucide-react";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

interface Step4SummariseProps {
  summaryData: any;
  onSummaryChange: (data: any) => void;
  onNext: () => void;
}

export function Step4Summarise({
  summaryData,
  onSummaryChange,
  onNext,
}: Step4SummariseProps) {
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages] = useState(2);
  const [zoom, setZoom] = useState(100);

  const sampleSummary = `Artificial Intelligence (AI) offers numerous advantages and has the potential to revolutionize various aspects of our lives. Here are some key advantages of AI:

1. **Automation:** AI can automate repetitive and mundane tasks, saving time and resources. It can handle large volumes of data, perform calculations, and execute processes much faster than humans, leading to increased productivity and efficiency.

2. **Decision-making:** AI systems can analyze vast amounts of data and identify patterns that humans might miss. This enables more informed and data-driven decision-making, especially in complex scenarios where multiple factors need to be considered.

3. **Improved accuracy:** AI algorithms can achieve high levels of accuracy and precision in tasks such as image recognition, natural language processing, and data analysis. This reduces human errors and improves the quality of outcomes.`;

  return (
    <div className="h-[calc(100vh-300px)]">
      <ResizablePanelGroup direction="horizontal" className="h-full">
        {/* Left Panel - Document Viewer */}
        <ResizablePanel defaultSize={50} minSize={30}>
          <Card className="h-full flex flex-col">
            <CardHeader className="bg-muted/50 border-b">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-4">
                  <Button variant="ghost" size="icon">
                    <MoreVertical className="h-4 w-4" />
                  </Button>
                  <span className="font-medium">File name</span>
                </div>
                <div className="flex items-center gap-4">
                  <div className="flex items-center gap-2">
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </Button>
                    <span className="text-sm">
                      {currentPage} / {totalPages}
                    </span>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setCurrentPage(Math.min(totalPages, currentPage + 1))}
                    >
                      <ChevronRight className="h-4 w-4" />
                    </Button>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setZoom(Math.max(50, zoom - 10))}
                    >
                      <ZoomOut className="h-4 w-4" />
                    </Button>
                    <span className="text-sm">{zoom}%</span>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setZoom(Math.min(200, zoom + 10))}
                    >
                      <ZoomIn className="h-4 w-4" />
                    </Button>
                  </div>
                  <Button variant="ghost" size="icon">
                    <Download className="h-4 w-4" />
                  </Button>
                  <Button variant="ghost" size="icon">
                    <MoreVertical className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent className="flex-1 overflow-auto p-8">
              <div
                style={{ zoom: `${zoom}%` }}
                className="prose max-w-none text-justify"
              >
                <p>
                  Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do
                  eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut
                  enim ad minim veniam, quis nostrud exercitation ullamco laboris
                  nisi ut aliquip ex ea commodo consequat.
                </p>
                <p>
                  Duis aute irure dolor in reprehenderit in voluptate velit esse
                  cillum dolore eu fugiat nulla pariatur. Excepteur sint occaecat
                  cupidatat non proident, sunt in culpa qui officia deserunt
                  mollit anim id est laborum.
                </p>
                <p>
                  Sed ut perspiciatis unde omnis iste natus error sit voluptatem
                  accusantium doloremque laudantium, totam rem aperiam, eaque ipsa
                  quae ab illo inventore veritatis et quasi architecto beatae vitae
                  dicta sunt explicabo.
                </p>
              </div>
            </CardContent>
          </Card>
        </ResizablePanel>

        <ResizableHandle />

        {/* Right Panel - Document Summary */}
        <ResizablePanel defaultSize={50} minSize={30}>
          <Card className="h-full flex flex-col">
            <CardHeader className="border-b">
              <div className="flex items-center justify-between">
                <div>
                  <CardTitle className="text-2xl">Document Summary</CardTitle>
                  <p className="text-sm text-muted-foreground mt-1">Loream Ipsum</p>
                </div>
                <Button variant="ghost" size="icon">
                  <Copy className="h-4 w-4" />
                </Button>
              </div>
            </CardHeader>
            <CardContent className="flex-1 overflow-auto p-6">
              <div className="prose max-w-none">
                <div className="whitespace-pre-wrap text-sm leading-relaxed">
                  {sampleSummary}
                </div>
              </div>
            </CardContent>
            <div className="border-t p-4 flex justify-end">
              <Button onClick={onNext} className="px-8">
                Next
              </Button>
            </div>
          </Card>
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  );
}

