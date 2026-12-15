import { redirect } from "next/navigation";

/**
 * `/` is the dashboard. The dashboard itself lives at `/workspace` so the
 * frame, the demo entry (`?mode=demo`) and the tool routes share one segment;
 * this route only forwards, which keeps a single implementation of the shell.
 *
 * The previous home page — the MLS lookup — now lives at `/properties`.
 */
export default function HomePage() {
  redirect("/workspace");
}
