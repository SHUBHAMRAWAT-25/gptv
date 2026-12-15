import { redirect } from "next/navigation";

/** The Image Summary page was replaced by the Document Parser; old links and bookmarks land there. */
export default function ImageOCRPage() {
  redirect("/document-parser");
}
