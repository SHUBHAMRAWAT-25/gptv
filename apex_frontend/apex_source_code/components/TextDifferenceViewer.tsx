"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Trash2, FileText, Edit } from "lucide-react";
import { compareTextDiff, DiffLine, DiffStatistics } from "@/lib/api/api-client";

export function TextDifferenceViewer() {
  const [originalContent, setOriginalContent] = useState("");
  const [changedContent, setChangedContent] = useState("");
  const [isEditMode, setIsEditMode] = useState(true);
  const [storedOriginal, setStoredOriginal] = useState("");
  const [storedChanged, setStoredChanged] = useState("");
  const [isComparing, setIsComparing] = useState(false);
  const [diffError, setDiffError] = useState<string | null>(null);
  const [editingPanel, setEditingPanel] = useState<"none" | "original" | "changed">("none");
  const [editContent, setEditContent] = useState("");

  // Backend diff result
  const [diffLines, setDiffLines] = useState<DiffLine[]>([]);
  const [diffStats, setDiffStats] = useState<DiffStatistics | null>(null);

  // Resizable container state
  const [containerWidth, setContainerWidth] = useState<string>('100%');
  const [containerHeight, setContainerHeight] = useState<string>('auto');
  const [isResizing, setIsResizing] = useState(false);
  const [startX, setStartX] = useState(0);
  const [startY, setStartY] = useState(0);
  const [startWidth, setStartWidth] = useState(0);
  const [startHeight, setStartHeight] = useState(0);
  // Store the last resized dimensions to preserve them after comparison
  const [lastResizedWidth, setLastResizedWidth] = useState<string>('100%');
  const [lastResizedHeight, setLastResizedHeight] = useState<string>('auto');
  const containerRef = useRef<HTMLDivElement>(null);
  const minContainerWidth = 600;
  const minContainerHeight = 400;

  const handleCompare = useCallback(async () => {
    if (!originalContent || !changedContent) {
      return;
    }

    setIsComparing(true);
    setDiffError(null);

    try {
      const response = await compareTextDiff(originalContent, changedContent);

      if (response.success) {
        setStoredOriginal(originalContent);
        setStoredChanged(changedContent);
        setIsEditMode(false);
        setDiffLines(response.lines);
        setDiffStats(response.statistics);
        // Restore the last resized dimensions after comparison
        if (lastResizedWidth !== '100%' || lastResizedHeight !== 'auto') {
          setContainerWidth(lastResizedWidth);
          setContainerHeight(lastResizedHeight);
        }
      } else {
        setDiffError("Failed to compute diff");
      }
    } catch (error) {
      console.error("Diff comparison error:", error);
      setDiffError("Failed to compare text differences. Please try again.");
    } finally {
      setIsComparing(false);
    }
  }, [originalContent, changedContent, lastResizedWidth, lastResizedHeight]);

  const handleEdit = useCallback(() => {
    setOriginalContent(storedOriginal);
    setChangedContent(storedChanged);
    setIsEditMode(true);
    setDiffLines([]);
    setDiffStats(null);
  }, [storedOriginal, storedChanged]);

  const handleClear = useCallback(() => {
    setOriginalContent("");
    setChangedContent("");
    setStoredOriginal("");
    setStoredChanged("");
    setIsEditMode(true);
    setDiffLines([]);
    setDiffStats(null);
    setDiffError(null);
  }, []);

  const handleStartEdit = useCallback((panel: "original" | "changed") => {
    if (panel === "original") {
      setEditContent(storedOriginal);
    } else {
      setEditContent(storedChanged);
    }
    setEditingPanel(panel);
  }, [storedOriginal, storedChanged]);

  const handleSaveEdit = useCallback(() => {
    if (editingPanel === "original") {
      setStoredOriginal(editContent);
      setOriginalContent(editContent);
    } else if (editingPanel === "changed") {
      setStoredChanged(editContent);
      setChangedContent(editContent);
    }
    setEditingPanel("none");
  }, [editingPanel, editContent]);

  const handleCancelEdit = useCallback(() => {
    setEditingPanel("none");
  }, []);

  // Resize event handlers
  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setIsResizing(true);
    setStartX(e.clientX);
    setStartY(e.clientY);
    // Get current container dimensions in pixels
    if (containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      setStartWidth(rect.width);
      setStartHeight(rect.height);
    }
  }, []);

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      if (!isResizing) return;
      const deltaX = e.clientX - startX;
      const deltaY = e.clientY - startY;
      const newWidth = Math.max(minContainerWidth, startWidth + deltaX);
      const newHeight = Math.max(minContainerHeight, startHeight + deltaY);
      setContainerWidth(`${newWidth}px`);
      setContainerHeight(`${newHeight}px`);
    };

    const handleMouseUp = (e: MouseEvent) => {
      setIsResizing(false);
      // Store the resized dimensions
      const finalWidth = startWidth + (e.clientX - startX);
      const finalHeight = startHeight + (e.clientY - startY);
      setLastResizedWidth(`${finalWidth}px`);
      setLastResizedHeight(`${finalHeight}px`);
    };

    if (isResizing) {
      document.addEventListener('mousemove', handleMouseMove);
      document.addEventListener('mouseup', handleMouseUp);
    }

    return () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };
  }, [isResizing, startX, startY, startWidth, startHeight]);

  // Map backend diff lines to UI format
  const getLineClass = useCallback((line: DiffLine, isOriginal: boolean) => {
    if (line.line_type === "unchanged") {
      return "";
    }

    if (isOriginal) {
      if (line.line_type === "removed") {
        return "bg-red-50 dark:bg-red-900/20";
      } else if (line.line_type === "modified") {
        return "bg-red-50 dark:bg-red-900/20";
      }
    } else {
      if (line.line_type === "added") {
        return "bg-green-50 dark:bg-green-900/20";
      } else if (line.line_type === "modified") {
        return "bg-green-50 dark:bg-green-900/20";
      }
    }

    return "";
  }, []);

  const getSegmentClass = useCallback((segment: { text: string; status: string }, isOriginal: boolean) => {
    // For original panel (left side), only show deleted characters in red
    if (isOriginal) {
      if (segment.status === "delete") {
        return "bg-red-200 dark:bg-red-800 text-red-900 dark:text-red-100";
      }
      // Don't show insert segments on original side
      if (segment.status === "insert") {
        return "";
      }
    }
    // For changed panel (right side), only show inserted characters in green
    else {
      if (segment.status === "insert") {
        return "bg-green-200 dark:bg-green-800 text-green-900 dark:text-green-100";
      }
      // Don't show delete segments on changed side
      if (segment.status === "delete") {
        return "";
      }
    }
    return "";
  }, []);

  return (
    <div className="flex-1 flex flex-col p-4 sm:p-6">
      <div className="flex gap-2 mb-4">
        {isEditMode ? (
          <>
            <Button onClick={handleCompare} disabled={!originalContent || !changedContent || isComparing}>
              {isComparing ? (
                <>
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent mr-2" />
                  Comparing...
                </>
              ) : (
                <>
                  <FileText className="h-4 w-4 mr-2" /> Compare
                </>
              )}
            </Button>
            <Button onClick={handleClear} variant="outline">
              <Trash2 className="h-4 w-4 mr-2" /> Clear
            </Button>
          </>
        ) : (
          <>
            <Button onClick={handleEdit} variant="outline">
              <Edit className="h-4 w-4 mr-2" /> Edit
            </Button>
            <Button onClick={handleClear} variant="outline">
              <Trash2 className="h-4 w-4 mr-2" /> Clear
            </Button>
          </>
        )}
      </div>

      {diffError && (
        <div className="text-red-500 text-sm bg-red-50 dark:bg-red-900/20 p-2 rounded mb-4">
          {diffError}
        </div>
      )}

      {/* Container wrapper for absolute positioning of resize handle */}
      <div className="relative w-full" style={{ height: containerHeight }}>
        <div
          ref={containerRef}
          className="grid grid-cols-1 lg:grid-cols-2 gap-4"
          style={{ width: containerWidth, height: containerHeight }}
        >
          <div className="flex flex-col">
            <h3 className="text-sm font-medium mb-2">Compare 1</h3>
            {isEditMode ? (
              <textarea
                value={originalContent}
                onChange={(e) => setOriginalContent(e.target.value)}
                className="flex-1 p-3 border rounded-md bg-card text-foreground font-mono text-sm"
                placeholder="Enter original content..."
                rows={10}
              />
            ) : (
              <div className="border rounded-md overflow-hidden flex flex-col">
                <div className="bg-muted px-3 py-2 text-sm font-medium border-b flex justify-between items-center">
                  <span>Compare 1 ({diffStats?.total_original || 0} lines)</span>
                  <Button
                    onClick={() => handleStartEdit("original")}
                    variant="ghost"
                    className="text-xs"
                  >
                    Edit
                  </Button>
                </div>
                {editingPanel === "original" ? (
                  <>
                    <textarea
                      value={editContent}
                      onChange={(e) => setEditContent(e.target.value)}
                      className="flex-1 p-3 border-t font-mono text-sm w-full h-full min-h-[200px]"
                    />
                    <div className="flex justify-end p-2 bg-muted border-t gap-2">
                      <Button onClick={handleCancelEdit} variant="outline">
                        Cancel
                      </Button>
                      <Button onClick={handleSaveEdit}>
                        Save
                      </Button>
                    </div>
                  </>
                ) : (
                  <div className="flex-1 overflow-auto font-mono text-sm max-h-[400px]">
                    {diffLines.map((line, idx) => {
                      // For removed lines, render a placeholder on the right side
                      if (line.line_type === "removed") {
                        return (
                          <div key={`orig-${line.original_line_num || idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                              {line.original_line_num || ""}
                            </div>
                            <div className={`flex-1 p-1 whitespace-pre-wrap ${getLineClass(line, true)}`}>
                              {line.original_segments ? (
                                line.original_segments
                                  .filter(segment => segment.status !== "insert")
                                  .map((segment, segIdx) => (
                                    <span
                                      key={`orig-${line.original_line_num}-${segIdx}`}
                                      className={getSegmentClass(segment, true)}
                                    >
                                      {segment.text}
                                    </span>
                                  ))
                              ) : (
                                <span>{line.original_text || ""}</span>
                              )}
                            </div>
                          </div>
                        );
                      }

                      // For added lines on the original side, render a grey placeholder
                      if (line.line_type === "added") {
                        return (
                          <div key={`orig-placeholder-${idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-gray-200 dark:bg-gray-700">
                              &nbsp;
                            </div>
                            <div className="flex-1 p-1 whitespace-pre-wrap bg-gray-200 dark:bg-gray-700">
                              &nbsp;
                            </div>
                          </div>
                        );
                      }

                      // For modified lines, render the original content
                      if (line.line_type === "modified") {
                        return (
                          <div key={`orig-${line.original_line_num || idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                              {line.original_line_num || ""}
                            </div>
                            <div className={`flex-1 p-1 whitespace-pre-wrap ${getLineClass(line, true)}`}>
                              {line.original_segments ? (
                                line.original_segments.map((segment, segIdx) => (
                                  <span
                                    key={`orig-${line.original_line_num}-${segIdx}`}
                                    className={getSegmentClass(segment, true)}
                                  >
                                    {segment.text}
                                  </span>
                                ))
                              ) : (
                                <span>{line.original_text || ""}</span>
                              )}
                            </div>
                          </div>
                        );
                      }

                      // For unchanged lines
                      return (
                        <div key={`orig-${line.original_line_num || idx}`} className="flex">
                          <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                            {line.original_line_num || ""}
                          </div>
                          <div className="flex-1 p-1 whitespace-pre-wrap">
                            {line.original_segments ? (
                              line.original_segments
                                .filter(segment => segment.status !== "insert")
                                .map((segment, segIdx) => (
                                  <span
                                    key={`orig-${line.original_line_num}-${segIdx}`}
                                    className={getSegmentClass(segment, true)}
                                  >
                                    {segment.text}
                                  </span>
                                ))
                            ) : (
                              <span>{line.original_text || ""}</span>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-col">
            <h3 className="text-sm font-medium mb-2">Compare 2</h3>
            {isEditMode ? (
              <textarea
                value={changedContent}
                onChange={(e) => setChangedContent(e.target.value)}
                className="flex-1 p-3 border rounded-md bg-card text-foreground font-mono text-sm"
                placeholder="Enter changed content..."
                rows={10}
              />
            ) : (
              <div className="border rounded-md overflow-hidden flex flex-col">
                <div className="bg-muted px-3 py-2 text-sm font-medium border-b flex justify-between items-center">
                  <span>Compare 2 ({diffStats?.total_changed || 0} lines)</span>
                  <Button
                    onClick={() => handleStartEdit("changed")}
                    variant="ghost"
                    className="text-xs"
                  >
                    Edit
                  </Button>
                </div>
                {editingPanel === "changed" ? (
                  <>
                    <textarea
                      value={editContent}
                      onChange={(e) => setEditContent(e.target.value)}
                      className="flex-1 p-3 border-t font-mono text-sm w-full h-full min-h-[200px]"
                    />
                    <div className="flex justify-end p-2 bg-muted border-t gap-2">
                      <Button onClick={handleCancelEdit} variant="outline">
                        Cancel
                      </Button>
                      <Button onClick={handleSaveEdit}>
                        Save
                      </Button>
                    </div>
                  </>
                ) : (
                  <div className="flex-1 overflow-auto font-mono text-sm max-h-[400px]">
                    {diffLines.map((line, idx) => {
                      // For added lines, render the content
                      if (line.line_type === "added") {
                        return (
                          <div key={`changed-${line.changed_line_num || idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                              {line.changed_line_num || ""}
                            </div>
                            <div className={`flex-1 p-1 whitespace-pre-wrap ${getLineClass(line, false)}`}>
                              {line.changed_segments ? (
                                line.changed_segments
                                  .filter(segment => segment.status !== "delete")
                                  .map((segment, segIdx) => (
                                    <span
                                      key={`changed-${line.changed_line_num}-${segIdx}`}
                                      className={getSegmentClass(segment, false)}
                                    >
                                      {segment.text}
                                    </span>
                                  ))
                              ) : (
                                <span>{line.changed_text || ""}</span>
                              )}
                            </div>
                          </div>
                        );
                      }

                      // For removed lines on the changed side, render a grey placeholder
                      if (line.line_type === "removed") {
                        return (
                          <div key={`changed-placeholder-${idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-gray-200 dark:bg-gray-700">
                              &nbsp;
                            </div>
                            <div className="flex-1 p-1 whitespace-pre-wrap bg-gray-200 dark:bg-gray-700">
                              &nbsp;
                            </div>
                          </div>
                        );
                      }

                      // For modified lines, render the changed content
                      if (line.line_type === "modified") {
                        return (
                          <div key={`changed-${line.changed_line_num || idx}`} className="flex">
                            <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                              {line.changed_line_num || ""}
                            </div>
                            <div className={`flex-1 p-1 whitespace-pre-wrap ${getLineClass(line, false)}`}>
                              {line.changed_segments ? (
                                line.changed_segments.map((segment, segIdx) => (
                                  <span
                                    key={`changed-${line.changed_line_num}-${segIdx}`}
                                    className={getSegmentClass(segment, false)}
                                  >
                                    {segment.text}
                                  </span>
                                ))
                              ) : (
                                <span>{line.changed_text || ""}</span>
                              )}
                            </div>
                          </div>
                        );
                      }

                      // For unchanged lines
                      return (
                        <div key={`changed-${line.changed_line_num || idx}`} className="flex">
                          <div className="w-8 text-right text-muted-foreground text-sm px-2 py-1 border-r bg-muted">
                            {line.changed_line_num || ""}
                          </div>
                          <div className="flex-1 p-1 whitespace-pre-wrap">
                            {line.changed_segments ? (
                              line.changed_segments
                                .filter(segment => segment.status !== "delete")
                                .map((segment, segIdx) => (
                                  <span
                                    key={`changed-${line.changed_line_num}-${segIdx}`}
                                    className={getSegmentClass(segment, false)}
                                  >
                                    {segment.text}
                                  </span>
                                ))
                            ) : (
                              <span>{line.changed_text || ""}</span>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Resize handle - positioned at bottom-right of container */}
          <div
            className="absolute bottom-0 right-0 w-4 h-4 cursor-nwse-resize z-10"
            onMouseDown={handleMouseDown}
            style={{
              position: 'absolute',
              bottom: '0',
              right: '0',
              width: '16px',
              height: '16px',
              cursor: 'nwse-resize',
              zIndex: 10
            }}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              className="text-muted-foreground opacity-50 hover:opacity-100 transition-opacity"
            >
              <path
                d="M12 4L16 8M16 12L12 16M4 4H12V12"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
        </div>
      </div>

      {!isEditMode && diffStats && (
        <div className="mt-2 text-sm text-muted-foreground">
          <span>Removed: {diffStats.removed} lines, </span>
          <span>Added: {diffStats.added} lines, </span>
          <span>Unchanged: {diffStats.unchanged} lines</span>
        </div>
      )}
    </div>
  );
}