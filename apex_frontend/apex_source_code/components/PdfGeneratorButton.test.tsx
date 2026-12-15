"use client";

import { render, screen, fireEvent } from "@testing-library/react";
import { PdfGeneratorButton } from "./PdfGeneratorButton";
import { describe, it, expect, vi, beforeEach } from "vitest";

// Mock the file-converter functions
vi.mock("@/lib/file-converter", () => ({
  createPdfFromText: vi.fn(() => new Blob([""], { type: "application/pdf" })),
  getFileDataUrl: vi.fn(() => "blob:mock-url"),
  downloadFile: vi.fn(),
}));

describe("PdfGeneratorButton", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("should render the PDF button with PDF icon", () => {
    render(<PdfGeneratorButton text="Test content" filename="test.pdf" />);

    // Check that the button is rendered
    const button = screen.getByTitle("Preview and download PDF");
    expect(button).toBeInTheDocument();

    // Check that the PDF icon is present (svg element)
    const svg = button.querySelector("svg");
    expect(svg).toBeInTheDocument();
    expect(svg?.getAttribute("viewBox")).toBe("0 0 24 24");
  });

  it("should open preview modal when clicked", () => {
    render(<PdfGeneratorButton text="Test content" filename="test.pdf" />);

    const button = screen.getByTitle("Preview and download PDF");
    fireEvent.click(button);

    // Check that modal is opened
    const modal = screen.getByRole("dialog");
    expect(modal).toBeInTheDocument();

    // Check modal title
    const title = screen.getByText("test.pdf");
    expect(title).toBeInTheDocument();
  });

  it("should call getFileDataUrl when preview is opened", () => {
    const { getFileDataUrl } = require("@/lib/file-converter");
    render(<PdfGeneratorButton text="Test content" filename="test.pdf" />);

    const button = screen.getByTitle("Preview and download PDF");
    fireEvent.click(button);

    expect(getFileDataUrl).toHaveBeenCalled();
  });

  it("should render download button in modal", () => {
    render(<PdfGeneratorButton text="Test content" filename="test.pdf" />);

    const button = screen.getByTitle("Preview and download PDF");
    fireEvent.click(button);

    const downloadButton = screen.getByText("Download");
    expect(downloadButton).toBeInTheDocument();
  });

  it("should close modal when close button is clicked", () => {
    render(<PdfGeneratorButton text="Test content" filename="test.pdf" />);

    const button = screen.getByTitle("Preview and download PDF");
    fireEvent.click(button);

    let modal = screen.getByRole("dialog");
    expect(modal).toBeInTheDocument();

    const closeButton = screen.getByRole("button", { name: /close/i });
    fireEvent.click(closeButton);

    // Modal should be removed
    expect(() => screen.getByRole("dialog")).toThrow();
  });
});