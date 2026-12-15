"use client";

import { useState } from "react";
import { SpeechPlayer } from "@/components/SpeechPlayer";

export default function TestSpeechPlayerPage() {
  const [testText, setTestText] = useState(
    "This is a test of the speech player component. It should show a real-time filling progress bar that syncs with TTS playback. The progress bar should animate smoothly as the text is spoken, and the play/pause/forward/backward controls should work correctly."
  );

  return (
    <div className="min-h-screen bg-background p-8">
      <div className="max-w-2xl mx-auto">
        <h1 className="text-2xl font-bold mb-6">Speech Player Test</h1>

        <div className="bg-card border border-border rounded-lg p-6 mb-6">
          <h2 className="text-lg font-semibold mb-4">Test Configuration</h2>

          <div className="mb-4">
            <label className="block text-sm font-medium mb-2">Test Text</label>
            <textarea
              value={testText}
              onChange={(e) => setTestText(e.target.value)}
              className="w-full h-32 p-3 border border-border rounded-md bg-background text-foreground"
              placeholder="Enter text to speak..."
            />
          </div>
        </div>

        <div className="bg-card border border-border rounded-lg p-6">
          <h2 className="text-lg font-semibold mb-4">Speech Player</h2>
          <div className="p-4 border border-border rounded-md bg-muted/30">
            <SpeechPlayer
              text={testText}
              messageId="test-message-123"
            />
          </div>
        </div>

        <div className="mt-6 text-sm text-muted-foreground">
          <p>✓ Progress bar should fill in real-time during playback</p>
          <p>✓ Play/pause button should toggle playback</p>
          <p>✓ Forward/backward buttons should skip 10 seconds</p>
          <p>✓ Seek bar should allow manual positioning</p>
          <p>✓ Cancel button should stop playback and hide controls</p>
        </div>
      </div>
    </div>
  );
}