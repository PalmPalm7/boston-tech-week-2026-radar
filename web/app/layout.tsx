import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Boston Tech Week 2026 Radar",
  description:
    "Real-time heat & scarcity ranking for Boston Tech Week 2026 events. Better UI than Partiful.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
